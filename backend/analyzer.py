"""Gemini-powered video analysis.

Wraps the Google Gemini (google-genai) SDK to:
  - upload a video to the Files API and wait until it is processed,
  - run the master analysis prompt and return structured JSON,
  - answer free-form questions about one or more uploaded videos.

The prompts live in ../Prompt.md (single source of truth). Edit that file to
change behavior; no code change needed.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

# --------------------------------------------------------------------------- #
#  Prompt loading (from Prompt.md)
# --------------------------------------------------------------------------- #

PROMPT_FILE = Path(__file__).resolve().parent.parent / "Prompt.md"

# Gemini context-cache lifetime for Q&A. A cache stores the already-tokenized
# video(s) + system prompt server-side so each follow-up question only sends the
# question text instead of re-ingesting the whole video. Caching is a cost/latency
# optimization only — the model sees identical content, so output is unchanged.
# Configurable; keep it well under the Files API's ~48h file lifetime.
CACHE_TTL_SECONDS = int(os.getenv("GEMINI_CACHE_TTL_SECONDS", "3600"))


def _extract_section(markdown: str, name: str) -> str:
    """Pull the text between <!-- BEGIN name --> and <!-- END name -->."""
    pattern = rf"<!--\s*BEGIN {name}\s*-->(.*?)<!--\s*END {name}\s*-->"
    match = re.search(pattern, markdown, re.DOTALL)
    if not match:
        raise ValueError(f"Could not find section '{name}' in {PROMPT_FILE}")
    return match.group(1).strip()


class Prompts:
    """Loads and caches the three prompt sections from Prompt.md."""

    def __init__(self) -> None:
        self.reload()

    def reload(self) -> None:
        text = PROMPT_FILE.read_text(encoding="utf-8")
        self.system = _extract_section(text, "SYSTEM")
        self.analysis = _extract_section(text, "ANALYSIS")
        self.qa = _extract_section(text, "QA")
        # Text-grounded Q&A prompt; optional so an older Prompt.md still loads.
        try:
            self.qa_text = _extract_section(text, "QA_TEXT")
        except ValueError:
            self.qa_text = self.qa


# --------------------------------------------------------------------------- #
#  Available models (single source of truth for the UI dropdown + .env default)
# --------------------------------------------------------------------------- #

DEFAULT_MODEL = "gemini-3.5-flash"

# Video-capable Gemini models offered in the UI dropdown (newest first).
# Keep in sync with .env.example.
AVAILABLE_MODELS: list[dict[str, str]] = [
    {"id": "gemini-3.8-flash",      "label": "Gemini 3.8 Flash — newest, most capable"},
    {"id": "gemini-3.7-flash",      "label": "Gemini 3.7 Flash"},
    {"id": "gemini-3.6-flash",      "label": "Gemini 3.6 Flash"},
    {"id": "gemini-3.5-flash",      "label": "Gemini 3.5 Flash — balanced (default)"},
    {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash Lite — fastest / cheapest"},
    {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash Lite — older, lighter"},
]

_VALID_MODEL_IDS = {m["id"] for m in AVAILABLE_MODELS}


def configured_default_model() -> str:
    """Model to pre-select: GEMINI_MODEL from .env if set, else DEFAULT_MODEL."""
    return (os.getenv("GEMINI_MODEL") or "").strip() or DEFAULT_MODEL


def list_available_models() -> list[dict[str, str]]:
    """Dropdown options. Prepend the .env-configured model if it isn't listed."""
    models = [dict(m) for m in AVAILABLE_MODELS]
    env_model = configured_default_model()
    if env_model not in _VALID_MODEL_IDS:
        models.insert(0, {"id": env_model, "label": f"{env_model} (from .env)"})
    return models


def is_allowed_model(model: str) -> bool:
    """True if `model` is one of the options we offer (incl. the .env default)."""
    return model in {m["id"] for m in list_available_models()}


# Categories whose block threshold the Gemini API lets callers configure.
_SAFETY_CATEGORIES = (
    "HARM_CATEGORY_HATE_SPEECH",
    "HARM_CATEGORY_DANGEROUS_CONTENT",
    "HARM_CATEGORY_HARASSMENT",
    "HARM_CATEGORY_SEXUALLY_EXPLICIT",
)
_VALID_THRESHOLDS = {
    "BLOCK_NONE", "BLOCK_ONLY_HIGH", "BLOCK_MEDIUM_AND_ABOVE",
    "BLOCK_LOW_AND_ABOVE", "OFF",
}


def _safety_settings():
    """Relax safety filters so this *analysis/validation* tool can describe and
    flag sensitive content (violence, nudity, etc.) instead of refusing it.
    Threshold is configurable via GEMINI_SAFETY_THRESHOLD (default BLOCK_NONE)."""
    threshold = os.getenv("GEMINI_SAFETY_THRESHOLD", "BLOCK_NONE").strip().upper()
    if threshold not in _VALID_THRESHOLDS:
        threshold = "BLOCK_NONE"
    try:
        return [
            types.SafetySetting(
                category=getattr(types.HarmCategory, c),
                threshold=getattr(types.HarmBlockThreshold, threshold),
            )
            for c in _SAFETY_CATEGORIES
        ]
    except Exception:  # noqa: BLE001 — never let safety-config break a request
        return None


# --------------------------------------------------------------------------- #
#  JSON helpers
# --------------------------------------------------------------------------- #


def _strip_fences(text: str) -> str:
    """Remove ```json ... ``` fences the model may add despite instructions."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _remove_trailing_commas(s: str) -> str:
    """Drop commas that sit right before a closing } or ] (invalid JSON)."""
    return re.sub(r",(\s*[}\]])", r"\1", s)


def _balance_json(s: str) -> str:
    """Best-effort repair of truncated JSON: close an open string and any
    unclosed objects/arrays so a partial-but-useful result can still be parsed."""
    in_str = False
    escape = False
    stack: list[str] = []
    for ch in s:
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if stack:
                stack.pop()
    result = s
    if in_str:
        result += '"'                      # close an unterminated string
    result = re.sub(r",\s*$", "", result)  # drop a dangling trailing comma
    for opener in reversed(stack):         # close unclosed brackets
        result += "}" if opener == "{" else "]"
    return result


def _parse_json(raw: str) -> dict[str, Any]:
    """Parse model output into a dict, tolerating fences, preamble/epilogue,
    trailing commas, and truncation (common when the model is overloaded)."""
    if raw is None or not str(raw).strip():
        raise ValueError(
            "The model returned an empty response (it may be overloaded or the "
            "content may have been blocked). Try again, or pick a different model."
        )
    text = _strip_fences(raw)

    # Candidate strings to try, narrowing toward the JSON object.
    candidates = [text]
    start = text.find("{")
    if start != -1:
        end = text.rfind("}")
        if end > start:
            candidates.append(text[start : end + 1])
        candidates.append(text[start:])  # from first "{" onward (handles truncation)

    # Repairs to attempt on each candidate, from gentlest to most aggressive.
    repairs = (
        lambda s: s,
        _remove_trailing_commas,
        lambda s: _balance_json(_remove_trailing_commas(s)),
    )

    last_err: Exception | None = None
    for cand in candidates:
        for repair in repairs:
            try:
                return json.loads(repair(cand))
            except json.JSONDecodeError as e:
                last_err = e
    raise ValueError(
        f"Could not parse the model's response as JSON ({last_err}). "
        "This usually happens when the model is overloaded and returns a "
        "truncated/garbled reply — try again, or choose a different model."
    )


# --------------------------------------------------------------------------- #
#  Analyzer
# --------------------------------------------------------------------------- #


class VideoAnalyzer:
    def __init__(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Copy .env.example to .env and add your key "
                "(get one at https://aistudio.google.com/apikey)."
            )
        self.client = genai.Client(api_key=api_key)
        # Fallback model when a request doesn't specify one.
        self.model = configured_default_model()
        self.prompts = Prompts()
        # Q&A context caches: (frozenset(file names), model) -> cache name.
        self._caches: dict[tuple, str] = {}
        # Models whose API doesn't support explicit context caching (404/unsupported):
        # once seen, we stop attempting caches.create for them and go straight to inline.
        self._cache_unsupported: set[str] = set()

    # -- Files API -------------------------------------------------------- #

    def upload_and_wait(self, path: str, display_name: str, timeout: int = 600):
        """Upload a local video and block until Gemini finishes processing it."""
        uploaded = self.client.files.upload(
            file=path,
            config=types.UploadFileConfig(display_name=display_name),
        )
        deadline = time.time() + timeout
        while True:
            state = getattr(uploaded.state, "name", str(uploaded.state))
            if state == "ACTIVE":
                return uploaded
            if state == "FAILED":
                raise RuntimeError(f"Gemini failed to process '{display_name}'.")
            if time.time() > deadline:
                raise TimeoutError(
                    f"Timed out after {timeout}s waiting for '{display_name}' to process."
                )
            time.sleep(3)
            uploaded = self.client.files.get(name=uploaded.name)

    def delete_file(self, name: str) -> bool:
        """Delete an uploaded file from Gemini's Files API. Returns True on success.

        Best-effort: Gemini auto-expires uploads after ~48h anyway, so a failure
        here is not fatal — but callers may want to report whether the explicit
        purge actually landed (e.g. for a client with strict data-handling needs).
        """
        try:
            self.client.files.delete(name=name)
            return True
        except Exception:
            return False

    # -- Q&A context caching --------------------------------------------- #
    # Reduces per-question token cost: the video(s) + system prompt are cached on
    # Gemini's side once, then each follow-up question reuses them instead of
    # re-sending (re-tokenizing) the whole video. Purely a cost/latency win —
    # cached content is byte-identical to sending it inline, so model output does
    # not change. Every path falls back to inline on any problem, so caching can
    # never break or alter Q&A: worst case it costs the same as before.

    @staticmethod
    def _cache_key(gemini_files: list, model: str | None) -> tuple | None:
        try:
            names = frozenset(getattr(f, "name", None) or str(f) for f in gemini_files)
        except Exception:
            return None
        return (names, model) if names else None

    def get_or_create_cache(self, gemini_files: list, model: str | None) -> str | None:
        """Return a CachedContent name for these files+model, creating it if needed.

        Returns None when caching is unavailable — content below Gemini's cache
        minimum token count, a model that doesn't support explicit caching, or any
        SDK error. Callers then send the files inline, with identical model output.
        """
        key = self._cache_key(gemini_files, model)
        if key is None:
            return None
        mdl = model or self.model
        if mdl in self._cache_unsupported:
            return None  # already known not to support caching — skip the wasted call
        existing = self._caches.get(key)
        if existing:
            return existing
        try:
            cache = self.client.caches.create(
                model=mdl,
                config=types.CreateCachedContentConfig(
                    contents=list(gemini_files),
                    system_instruction=self.prompts.system,
                    ttl=f"{CACHE_TTL_SECONDS}s",
                ),
            )
        except Exception as e:  # noqa: BLE001 — caching is best-effort; fall back inline
            msg = str(e).lower()
            if any(h in msg for h in ("404", "not found", "does not support", "unsupported", "not supported")):
                # Permanent for this model — stop retrying it on every question.
                self._cache_unsupported.add(mdl)
                print(f"[cache] model '{mdl}' does not support context caching; using inline Q&A from now on.")
            else:
                print(f"[cache] not cached this time, using inline Q&A ({e})")
            return None
        self._caches[key] = cache.name
        return cache.name

    def invalidate_cache(self, gemini_files: list, model: str | None) -> None:
        """Drop (and best-effort delete) the cache for these files+model."""
        key = self._cache_key(gemini_files, model)
        if key and key in self._caches:
            name = self._caches.pop(key)
            try:
                self.client.caches.delete(name=name)
            except Exception:
                pass

    def drop_caches_for(self, gemini_name: str) -> None:
        """Remove every cache that references a now-deleted uploaded file."""
        for key in [k for k in self._caches if gemini_name in k[0]]:
            name = self._caches.pop(key)
            try:
                self.client.caches.delete(name=name)
            except Exception:
                pass

    # -- Generation with retry ------------------------------------------- #

    def _error_code(self, err: Exception) -> int | None:
        """Best-effort HTTP status code for an SDK error."""
        code = getattr(err, "code", None) or getattr(err, "status_code", None)
        if code is None:
            m = re.match(r"\s*(\d{3})\b", str(err))  # e.g. "429 RESOURCE_EXHAUSTED: ..."
            if m:
                code = int(m.group(1))
        return code if isinstance(code, int) else None

    def _classify(self, err: Exception) -> str:
        """'rate_limit' (429/quota), 'overload' (5xx/unavailable), or 'other'."""
        code = self._error_code(err)
        msg = str(err).lower()
        if code == 429 or any(h in msg for h in ("resource_exhausted", "quota", "rate limit", "too many requests")):
            return "rate_limit"
        if code in {500, 502, 503, 504} or any(h in msg for h in ("unavailable", "overloaded", "high demand", "try again", "internal error")):
            return "overload"
        return "other"

    def _is_transient(self, err: Exception) -> bool:
        return self._classify(err) in ("rate_limit", "overload")

    def _generate(self, *, model: str | None = None, max_attempts: int = 4, base_delay: float = 2.0, **kwargs):
        """Call generate_content, retrying transient errors with exponential backoff."""
        use_model = (model or "").strip() or self.model
        last_err: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                return self.client.models.generate_content(model=use_model, **kwargs)
            except Exception as err:  # noqa: BLE001
                last_err = err
                if attempt >= max_attempts or not self._is_transient(err):
                    break
                delay = min(base_delay * (2 ** (attempt - 1)), 20.0)
                print(f"[retry] {use_model} attempt {attempt} failed ({err}); retrying in {delay:.0f}s")
                time.sleep(delay)
        # Give the caller a clean, actionable message tailored to the real cause.
        if last_err is not None and self._is_transient(last_err):
            if self._classify(last_err) == "rate_limit":
                raise RuntimeError(
                    f"Gemini rejected the request with a rate-limit / quota error (HTTP 429) "
                    f"after {max_attempts} tries. This is NOT general overload, and switching "
                    f"models will not help — the quota is per project/API key. Video analysis "
                    f"is very token-heavy, so free-tier limits are easy to hit. Options: wait a "
                    f"minute and retry, use a shorter/smaller video, or enable billing on your "
                    f"key at https://aistudio.google.com/ to raise the limits."
                ) from last_err
            raise RuntimeError(
                f"The model '{use_model}' is busy/overloaded (tried {max_attempts} times). "
                "Please try again in a moment, or pick a different model from the dropdown "
                "(e.g. Gemini 3.5 Flash Lite is lighter and less likely to be overloaded)."
            ) from last_err
        raise last_err  # type: ignore[misc]

    # -- Analysis --------------------------------------------------------- #

    def _analysis_config(self, temperature: float) -> "types.GenerateContentConfig":
        """Build the generation config for an analysis call."""
        kw: dict[str, Any] = dict(
            system_instruction=self.prompts.system,
            temperature=temperature,
            response_mime_type="application/json",
        )
        ss = _safety_settings()
        if ss:
            kw["safety_settings"] = ss
        # Optional: raise the output cap for long videos to avoid truncated JSON.
        # Only applied when set, so we never lower the model's own default.
        mot = os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "").strip()
        if mot.isdigit():
            kw["max_output_tokens"] = int(mot)
        return types.GenerateContentConfig(**kw)

    def analyze(
        self,
        gemini_file,
        custom_instructions: str = "",
        model: str | None = None,
        max_attempts: int = 3,
    ) -> dict[str, Any]:
        """Run the full structured analysis on an already-uploaded file.

        Self-healing: if the model returns something that can't be parsed as JSON
        (common under overload — trailing commas, truncation, stray prose), the
        request is retried with a stricter "valid JSON only" correction and a
        lower temperature, up to `max_attempts` times before giving up.
        """
        self.prompts.reload()  # pick up edits to Prompt.md without a restart
        base_instruction = self.prompts.analysis
        if custom_instructions.strip():
            base_instruction += (
                "\n\n### CUSTOM\nThe user supplied these extra instructions/questions; "
                "address them in `custom_findings`:\n" + custom_instructions.strip()
            )

        last_err: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            instruction = base_instruction
            temperature = 0.2
            if attempt > 1:
                # Self-heal: tell the model its last reply was invalid and tighten up.
                temperature = 0.1
                instruction += (
                    "\n\n### IMPORTANT — OUTPUT FORMAT CORRECTION\n"
                    "Your previous reply could NOT be parsed as JSON. Return ONLY a "
                    "single valid JSON object that matches the schema above — no "
                    "markdown fences, no comments, no trailing commas, and no text "
                    "before or after the object."
                )

            response = self._generate(
                model=model,
                contents=[gemini_file, instruction],
                config=self._analysis_config(temperature),
            )
            try:
                return _parse_json(response.text)
            except (ValueError, json.JSONDecodeError) as e:
                last_err = e
                snippet = (response.text or "")[:500].replace("\n", " ")
                print(
                    f"[self-heal] analyze attempt {attempt}/{max_attempts}: "
                    f"unparseable JSON ({e}). Raw start: {snippet!r}"
                )

        raise RuntimeError(
            f"The model returned invalid JSON after {max_attempts} attempts "
            f"({last_err}). It is likely overloaded — please try again in a moment, "
            "or pick a different model from the dropdown."
        )

    # -- Q&A -------------------------------------------------------------- #

    def ask(
        self,
        gemini_files: list,
        question: str,
        model: str | None = None,
        cache_name: str | None = None,
    ) -> str:
        """Answer a free-form question about one or more uploaded videos.

        When `cache_name` is given, the video(s) + system prompt come from the
        server-side context cache and only the question text is sent; otherwise
        the files are sent inline. Both paths feed the model identical content.
        """
        self.prompts.reload()
        prompt = self.prompts.qa.replace("{question}", question.strip())
        qa_cfg: dict[str, Any] = dict(
            temperature=0.2,  # low temperature keeps answers grounded (anti-hallucination)
        )
        ss = _safety_settings()
        if ss:
            qa_cfg["safety_settings"] = ss

        if cache_name:
            # Video + system instruction live in the cache; send only the question.
            qa_cfg["cached_content"] = cache_name
            contents: list[Any] = [prompt]
        else:
            qa_cfg["system_instruction"] = self.prompts.system
            contents = list(gemini_files) + [prompt]

        response = self._generate(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(**qa_cfg),
        )
        return (response.text or "").strip()

    def ask_text(
        self,
        videos: list[tuple[str, dict]],
        question: str,
        model: str | None = None,
    ) -> str:
        """Answer a follow-up question from the stored analysis — no video re-sent.

        `videos` is a list of (label, analysis_dict). The analysis JSON is sent as
        text grounding, so Q&A is fast and cheap: the heavy video tokens are never
        re-ingested. The trade-off is that answers are limited to what the analysis
        already captured (handled by the QA_TEXT prompt, which says so plainly).
        """
        self.prompts.reload()
        parts = []
        for i, (label, analysis) in enumerate(videos, 1):
            body = json.dumps(analysis, ensure_ascii=False)
            parts.append(f"### Video {i}: {label}\n{body}")
        context = "\n\n".join(parts) if parts else "(no analysis available)"
        prompt = (
            self.prompts.qa_text
            .replace("{context}", context)
            .replace("{question}", question.strip())
        )
        qa_cfg: dict[str, Any] = dict(
            temperature=0.2,
            system_instruction=self.prompts.system,
        )
        ss = _safety_settings()
        if ss:
            qa_cfg["safety_settings"] = ss

        response = self._generate(
            model=model,
            contents=[prompt],
            config=types.GenerateContentConfig(**qa_cfg),
        )
        return (response.text or "").strip()
