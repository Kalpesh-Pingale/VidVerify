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


# --------------------------------------------------------------------------- #
#  JSON helpers
# --------------------------------------------------------------------------- #


def _parse_json(raw: str) -> dict[str, Any]:
    """Parse model output into a dict, tolerating stray fences/preamble."""
    if raw is None:
        raise ValueError("Model returned an empty response.")
    text = raw.strip()
    # Strip ```json ... ``` fences if the model added them despite instructions.
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Fall back to the first balanced {...} block.
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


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

    def delete_file(self, name: str) -> None:
        try:
            self.client.files.delete(name=name)
        except Exception:
            pass  # best-effort cleanup; files auto-expire after 48h anyway

    # -- Generation with retry ------------------------------------------- #

    # Transient conditions worth retrying: overload (503), rate limit (429),
    # and gateway/internal errors.
    _RETRY_CODES = {429, 500, 502, 503, 504}
    _RETRY_HINTS = ("unavailable", "overloaded", "high demand", "resource_exhausted", "try again")

    def _is_transient(self, err: Exception) -> bool:
        code = getattr(err, "code", None) or getattr(err, "status_code", None)
        if code in self._RETRY_CODES:
            return True
        msg = str(err).lower()
        return any(h in msg for h in self._RETRY_HINTS)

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
        # Give the caller a clean, actionable message for the common overload case.
        if last_err is not None and self._is_transient(last_err):
            raise RuntimeError(
                f"The model '{use_model}' is busy/overloaded (tried {max_attempts} times). "
                "Please try again in a moment, or pick a different model from the dropdown "
                "(e.g. Gemini 3.5 Flash Lite is lighter and less likely to be overloaded)."
            ) from last_err
        raise last_err  # type: ignore[misc]

    # -- Analysis --------------------------------------------------------- #

    def analyze(self, gemini_file, custom_instructions: str = "", model: str | None = None) -> dict[str, Any]:
        """Run the full structured analysis on an already-uploaded file."""
        self.prompts.reload()  # pick up edits to Prompt.md without a restart
        instruction = self.prompts.analysis
        if custom_instructions.strip():
            instruction += (
                "\n\n### CUSTOM\nThe user supplied these extra instructions/questions; "
                "address them in `custom_findings`:\n" + custom_instructions.strip()
            )

        response = self._generate(
            model=model,
            contents=[gemini_file, instruction],
            config=types.GenerateContentConfig(
                system_instruction=self.prompts.system,
                temperature=0.2,
                response_mime_type="application/json",
            ),
        )
        return _parse_json(response.text)

    # -- Q&A -------------------------------------------------------------- #

    def ask(self, gemini_files: list, question: str, model: str | None = None) -> str:
        """Answer a free-form question about one or more uploaded videos."""
        self.prompts.reload()
        prompt = self.prompts.qa.replace("{question}", question.strip())
        contents: list[Any] = list(gemini_files)
        contents.append(prompt)
        response = self._generate(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=self.prompts.system,
                temperature=0.2,  # low temperature keeps answers grounded (anti-hallucination)
            ),
        )
        return (response.text or "").strip()
