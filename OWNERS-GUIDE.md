# ❓ VidVerify — Owner's Q&A + Technical Reference

**Audience:** me (Kalpesh), as the owner of this app — to understand every
important implementation detail, present the POC to the device / media QA team,
and field any question confidently.

**How to use it:**
- **Part 1 — Q&A for the team** (§A–§J): the questions a professional
  device-testing team is most likely to ask, with honest answers and examples.
- **Part 2 — Owner's technical reference** (§K–§U): how the app actually works
  inside — architecture, every config knob, the AI prompt, the scorecard math,
  reliability/safety behavior, deployment, API, and a glossary. This is the part
  to read so nothing about my own app surprises me (like video deletion,
  re-analysis/caching, or codec vs. container did).

Where an answer depends on *their* environment or a decision they must make, it
says so — don't bluff. Facts are tied to the code so I can show them on request.

---

# PART 1 — Q&A FOR THE TEAM

> **Golden rule for the pitch:** position VidVerify as a **deterministic
> pre-flight gate** that *reduces and prioritizes* manual device testing — **not**
> as a replacement for it. Overclaiming to people who test these devices for a
> living will cost credibility. Under-promise the scope, be precise about the
> caveats, and let the determinism speak for itself.

---

## A. What it is & scope

**Q: In one line, what does VidVerify do?**
It analyzes an uploaded video on two independent tracks: (1) **deterministic
technical facts** read from the file with `ffprobe` (codec, container, resolution,
etc.) → platform-readiness + device-compatibility verdicts; and (2) **AI content
analysis** (Google Gemini) → scenes, transcript, OCR, PII, abusive language,
categorization, QA checks. A top-of-report **scorecard** summarizes it.

**Q: What problem does it solve for a device-testing team specifically?**
It catches "this file will never play on target X" **before** anyone loads it onto
hardware — collapsing the codec/container part of the device matrix into an instant,
reproducible check, so manual testing starts on the files actually worth testing.

**Q: What does it NOT do?**
It does not play the file on a real device. It cannot catch hardware-decoder
quirks, chipset bugs, buffering/network behavior, DRM, app-specific players, HDR
tone-mapping, A/V drift *during* playback, or UI integration. See
[§B](#b-device-compatibility-the-core-for-this-team) and [§J](#j-known-limitations-be-upfront).

---

## B. Device compatibility (the core for this team)

**Q: How is device compatibility decided today?**
Two checks only: **video codec** and **container**, compared against a per-device
table. See `check_devices()` in
[backend/mediaprobe.py:323](backend/mediaprobe.py#L323) and the `DEVICE_TARGETS`
table at [backend/mediaprobe.py:272](backend/mediaprobe.py#L272).

**Q: What are the possible verdicts?**
- **supported** — codec *and* container are in the device's table.
- **likely** — codec is fine, but the container may need remuxing (e.g. MKV → MP4).
- **unsupported** — codec is not supported on that target.
- **unknown** — couldn't read codec/container.

**Q: Does it check resolution / aspect ratio / duration for devices?**
**No** — those are checked only in the separate **platform-readiness** feature
(Instagram/TikTok/YouTube/X), `check_platforms()` at
[backend/mediaprobe.py:212](backend/mediaprobe.py#L212). Device compatibility is
codec + container only today. (Profile/level, bit depth and audio codec are
planned — Phase 5 in [ROADMAP.md](ROADMAP.md).)

**Q: Where does the device support data come from? How is it kept current?**
*(They will ask this first — have the answer ready.)*
Today it's a hand-maintained table I seeded from general knowledge. It will go
stale as OS/hardware versions change. **The plan I'm proposing is to replace my
generic lists with the team's own verified device-lab results**, with a source +
date on each row, so every verdict traces back to a real test. Example of the
enriched row shape:
```python
{"name": "Apple TV 4K (3rd gen)", "video_codecs": ["h264", "hevc", "av1"],
 "containers": ["mp4", "mov", "m4v"],
 "source": "QA device lab, verified 2026-11", "owner": "device-test team",
 "notes": "10-bit HEVC/HDR OK; no VP9."}
```
Maintenance story: *when the lab verifies a new device/OS, update one row.*

**Q: Walk me through a concrete example.**
An editor uploads an **AV1-in-MP4** file.
- Generic table says "Apple TV — supported" (AV1 is listed).
- But if the deployed fleet is older Apple TV HD boxes (no AV1 decode), that's
  **wrong** and a tester wastes time.
- With the lab's table it correctly splits "Apple TV 4K (3rd gen) — supported"
  from "Apple TV HD — unsupported, transcode to H.264." Same file, right answer,
  no hardware time spent discovering it.

**Q: Can it tell us *how* to fix an incompatible file?**
Partly — it says *what's* wrong (unsupported codec, or container needs remux). It
does not run the transcode. A "recommended transcode command" could be a future
add if useful.

---

## C. Deterministic vs AI — the trust model

**Q: Which results can we trust as facts, and which are AI judgments?**
This is the most important distinction to communicate:

| Layer | Engine | Nature | Trust |
|---|---|---|---|
| Codec/container/resolution/fps/duration | `ffprobe` | Deterministic file facts | **High** — reproducible, auditable |
| Platform-readiness & device verdicts | Table logic over ffprobe facts | Deterministic *given the table* | High logic; table accuracy is on us |
| Scorecard / grade | Frontend math over flags | Deterministic | **High** — same inputs → same score |
| Scenes, transcript, OCR, PII, abusive language, categorization | Gemini (AI) | Probabilistic | **Review-grade** — may miss/misjudge |

**Q: Does the AI influence the device verdicts?**
**No.** Device and platform verdicts are 100% deterministic — Gemini is not
involved (stated in [ROADMAP.md](ROADMAP.md) and enforced in the code paths).

---

## D. Accuracy, false positives / negatives

**Q: Can the device check be wrong?**
Yes, in two bounded ways: (1) **stale/coarse table** — the fix is the lab-sourced
table in [§B](#b-device-compatibility-the-core-for-this-team); (2) **codec-only
granularity** — e.g. a device "supports HEVC" in the table but chokes on 10-bit
HDR HEVC. Phase 5 (profile/level + bit depth + audio codec) closes most of gap (2).

**Q: Which way does it err?**
The `likely` verdict is deliberately cautious (flags container-remux rather than
claiming success). The risk to watch is a **false "supported"** from an
over-broad table row — which is exactly why lab-verified data matters.

**Q: What about the AI parts' accuracy?**
Treated as **flags for human review**, not verdicts. PII detection in particular
"may miss fast or blurred items — not exhaustive" (see
[ROADMAP.md](ROADMAP.md), Phase 2). Low temperature + grounding + self-heal JSON
parsing reduce hallucination but don't eliminate it.

---

## E. Data, privacy & security *(critical for a media client)*

**Q: Where does our video go? Does it leave our environment?**
Be fully transparent: the uploaded file is (1) written to a **temp directory** on
the server, (2) read **locally** by `ffprobe` (no network), and (3) **uploaded to
Google's Gemini Files API** for the AI analysis. See
[backend/main.py:129-152](backend/main.py#L129-L152). So **content does leave to
Google** for the AI track. The ffprobe track is fully local.

**Q: Is the file deleted afterwards?**
- **Local temp copy:** yes — removed in a `finally` block after each file
  ([backend/main.py](backend/main.py)). Nothing persists on our own server.
- **Gemini copy:** kept on Google's servers so follow-up Q&A works, and otherwise
  auto-expires after ≈48h. It can now be **purged on demand** via
  `DELETE /api/videos/{video_id}` (one video) or `DELETE /api/videos` (all) —
  these call `delete_file` ([backend/analyzer.py](backend/analyzer.py), returns
  whether the purge landed) and drop the registry entry. *Note: since Q&A is now
  text-first (answers from the stored analysis, not the video), follow-up Q&A still
  works after a purge as long as the analysis is in memory — it's the server
  restart, not the purge, that ends Q&A.* **Still open for production:** auto-purge
  on a timer/session-end and a UI "delete" button — today purge is API-only.

**Q: Is analysis state persisted?**
No database — results live in an **in-memory dict** (`VIDEOS` in
[backend/main.py](backend/main.py)) and are lost on restart. Good for a POC;
note it's not durable storage.

**Q: Can this run without sending content to Google?**
The **technical / device / platform checks can** — they're pure ffprobe and need
no AI. The content-analysis features (transcript, PII, etc.) require Gemini today.
A fully on-prem content track would be a separate, larger effort. This split is a
strong selling point: *the device-testing value needs no external AI at all.*

**Q: Any auth / access control?**
This is a POC — call out that production would need auth, audit logging, and a
data-retention/DPA review with the client's security team. Don't present it as
production-hardened.

---

## F. Inputs, formats & limits

**Q: What file types are accepted?**
`.mp4, .mov, .webm, .mkv, .avi, .m4v, .mpeg, .mpg, .3gp, .flv, .wmv`
(`ALLOWED_EXT`, [backend/main.py:40](backend/main.py#L40)).

**Q: Max file size?**
Default **500 MB**, configurable via `MAX_UPLOAD_MB`
([backend/main.py:44](backend/main.py#L44)).

**Q: Can it batch multiple videos?**
Yes — the analyze endpoint loops over multiple files, and cross-video Q&A is
supported ([backend/main.py](backend/main.py)).

**Q: What if ffprobe isn't installed on the host?**
Graceful fallback — the technical section is skipped with a note; the rest of the
app still works. Binary resolved via `FFPROBE_PATH` → `PATH` → optional
`static-ffmpeg` package ([backend/mediaprobe.py:34](backend/mediaprobe.py#L34)).

---

## G. Cost, rate limits & scale

**Q: What does it cost to run?**
The ffprobe track is effectively free (local CPU). The cost driver is **Gemini** —
video analysis is token-heavy.

**Q: Free vs paid Gemini key?**
A paid/billing key fixes the *operational* limits (far fewer `429` quota errors,
higher `max_output_tokens` → fewer truncated JSON replies, higher throughput). It
does **not** change what Gemini fundamentally can't do (read codecs, measure
strobe timing). Full write-up in [ROADMAP.md](ROADMAP.md). **The device-testing
value does not depend on the Gemini tier at all** — reinforce this.

**Q: Will it scale to our volume?**
As a POC, it's single-instance with in-memory state. The deterministic track
scales trivially; the AI track is bounded by Gemini quota and cost. Production
scale = a sizing/architecture conversation.

**Q: Does each follow-up question re-upload or re-analyze the video?**
No — and as of 2026-12-16 Q&A no longer re-sends the video at all:
- **Re-upload?** No. The video is uploaded to Gemini **once** at analysis time.
- **Re-run the full structured analysis?** No.
- **Re-send the video to the model?** **No (current default).** Q&A is now
  **text-first**: it answers from each video's **stored analysis JSON** (summaries,
  transcript, OCR, flags, QA checks, …), not the video. The heavy video tokens are
  never re-ingested, so Q&A is fast and cheap. See `ask_text(...)` in
  [backend/analyzer.py](backend/analyzer.py) and the `QA_TEXT` prompt in
  [Prompt.md](Prompt.md), wired into `/api/ask` in [backend/main.py](backend/main.py).

**Q: What's the trade-off of text-first Q&A?**
Answers are **limited to what the analysis already captured**. The model isn't
re-watching the footage, so a question about a detail the analysis didn't record
("what colour is the third car's numberplate?") gets an honest "not in the
analysis — re-analyze for a fresh look," not a guess (the `QA_TEXT` prompt enforces
this). For most follow-ups — "what's said at 00:12?", "summarise the threats",
"compare the two clips" — the analysis has everything, and it's near-instant.

**Q: Why not the Gemini context caching we built?**
The code is still there (`get_or_create_cache` / `ask(..., cache_name=...)`), but
**explicit caching isn't available on every model** — `gemini-3.8-flash` returns
**404 Not Found** on `caches.create` (observed 2026-12-16), so caching fell back to
re-sending the whole video **inline on every question**, which — with model
**overload (503)** retries on top — made Q&A take minutes. Text-first sidesteps the
whole problem: no video re-send, caching-capable model or not. The caching path is
retained for a possible future "re-examine video" toggle (hybrid Q&A); the backend
also now remembers a model that 404s and stops retrying it (`_cache_unsupported`).

---

## H. Integration & adoption

**Q: How would this fit our existing QA workflow?**
Options to discuss: (a) a pre-ingest **gate** that rejects/flags files before they
reach the device lab; (b) a **batch triage** over a content drop; (c) a report
artifact (PDF export exists) attached to a test ticket. The deterministic verdicts
are the natural automation point.

**Q: Is there an API, or only the UI?**
There's an HTTP API (`/api/...` endpoints in [backend/main.py](backend/main.py)) —
so it can be scripted/CI-integrated, not just used through the web UI.

**Q: How do we make it "ours"?**
Seed the device tables from the lab's results ([§B](#b-device-compatibility-the-core-for-this-team)),
and tell me which checks matter → I scope Phase 6 to those.

---

## I. Roadmap & what the team can request

**Q: What's already built vs planned?**
Built: Phases 1–3 (content analysis, scorecard+PII, ffprobe device/platform
engine). Planned: Phase 4 (caption/accessibility), **Phase 5** (richer device
verdict — profile/level, bit depth/HDR, audio codec), **Phase 6** (deterministic
ffprobe validation suite: integrity, A/V sync, VFR, extra streams, rotation,
bitrate sanity, metadata/GPS leak, faststart, GOP). Full detail in
[ROADMAP.md](ROADMAP.md).

**Q: What's the one question I should ask them?**
"Which of these checks would actually save your team time?" — then scope Phase 5/6
to their answer rather than building speculatively.

---

## J. Known limitations — be upfront

- **Device tables can be stale/coarse** until seeded with lab data; label results
  "likely," not "guaranteed."
- **Device check is codec+container only** today (no profile/level/HDR/audio yet).
- **ffprobe reads headers, never decodes frames** — so no strobe/flash, visual
  quality, caption accuracy, or scene content from the technical track (those are
  deferred or AI-side, and the AI side is review-grade).
- **AI outputs are probabilistic** — flags for human review, PII not exhaustive.
- **Content is sent to Google Gemini** for the AI track; Gemini-side deletion not
  yet wired; no DB, no auth — it's a POC, not production-hardened.

*Saying these out loud first is what earns a testing team's trust — they already
know the gaps exist; showing I know them too is the credibility win.*

---

# PART 2 — OWNER'S TECHNICAL REFERENCE

Everything below is how the app works internally. Read it once so no question
about my own app catches me out.

## K. Architecture at a glance

> Full version — component ownership, both data-flow diagrams, state model, and
> design trade-offs — is in **[ARCHITECTURE.md](ARCHITECTURE.md)**. This is the
> quick summary.

Five pieces, nothing more:

| File | Role |
|---|---|
| [backend/main.py](backend/main.py) | FastAPI server — HTTP endpoints, upload handling, temp files, the in-memory video registry, wiring of the two engines |
| [backend/analyzer.py](backend/analyzer.py) | The **Gemini (AI)** engine — upload, analysis, Q&A, context caching, retries, JSON self-heal, safety settings, model list |
| [backend/mediaprobe.py](backend/mediaprobe.py) | The **ffprobe (deterministic)** engine — metadata extraction, platform-readiness, device compatibility |
| [Prompt.md](Prompt.md) | The entire AI prompt (system + analysis + Q&A). Editable without touching code |
| [backend/static/index.html](backend/static/index.html) | The whole single-page UI + the **scorecard** math (runs in the browser) |

**Analyze flow** (`POST /api/analyze`): validate extension → stream to a temp dir
(size-capped) → **ffprobe runs locally** → **upload to Gemini + run analysis** →
store `video_id → {gemini_name, filename, analysis}` in memory → delete temp dir →
return `analysis` + `media_technical` (ffprobe results) + `model`. The browser
then renders the report and computes the scorecard.

**Ask flow** (`POST /api/ask`): look up stored Gemini file handles → get/create a
context cache → ask Gemini the question grounded in the video(s) → return text.

**Worked example — one upload, start to finish.** Say I upload `promo_clip.mkv`
(HEVC video, AC-3 audio, 1080p, 9:16, 45s):
1. Extension `.mkv` is allowed → streamed to a temp folder (rejected if > 500 MB).
2. **ffprobe (local)** reads: container `matroska`, codec `hevc`, 1080×1920, 9:16,
   30 fps, audio `ac3`. From this it produces the device table (e.g. *iPhone →
   "likely (needs remux to MP4)"* because HEVC is fine but MKV isn't; *PlayStation
   → supported*) and platform table (e.g. *Instagram Reels → pass*; *X/Twitter →
   fail*, H.264-only).
3. **Gemini (AI)** watches/listens and returns the big JSON: scenes, transcript,
   PII, abusive language, QA checks, etc.
4. The browser renders the report and computes the **scorecard** from that JSON.
5. Temp folder is deleted; the Gemini copy stays so I can ask follow-ups.
6. I ask *"What's said at 00:12?"* → `/api/ask` reuses the cached video and answers
   with a timestamped quote — without re-uploading or re-analyzing.

## L. Configuration — every environment variable

Set these in `.env` (loaded from the project root). Only the API key is required.

| Variable | Default | What it does |
|---|---|---|
| `GEMINI_API_KEY` *(or `GOOGLE_API_KEY`)* | — **required** | Google Gemini API key. Without it the server boots but analysis fails with a clear error |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Default model to pre-select. If it isn't in the built-in list it's still offered, labelled "(from .env)" |
| `GEMINI_SAFETY_THRESHOLD` | `BLOCK_NONE` | How aggressively Gemini blocks sensitive content. **Default is fully relaxed on purpose** — see §Q |
| `GEMINI_MAX_OUTPUT_TOKENS` | *(unset)* | Raises the output cap for long videos to avoid truncated JSON. Only ever *raises*, never lowers, the model default |
| `GEMINI_CACHE_TTL_SECONDS` | `3600` | Lifetime of the Q&A context cache (§G). Keep well under the ~48h Gemini file life |
| `MAX_UPLOAD_MB` | `500` | Per-file upload size limit; a larger file returns HTTP 413 |
| `FFPROBE_PATH` | *(unset)* | Absolute path to the `ffprobe` binary, checked before `PATH` (§R) |

**Example `.env`:**
```dotenv
GEMINI_API_KEY=AIza...your_key...
GEMINI_MODEL=gemini-3.5-flash
MAX_UPLOAD_MB=500
GEMINI_CACHE_TTL_SECONDS=3600
# Only if ffprobe isn't on PATH (typical on Windows without a system install):
FFPROBE_PATH=C:\tools\ffmpeg\bin\ffprobe.exe
# Raise only if long videos return truncated JSON:
# GEMINI_MAX_OUTPUT_TOKENS=16384
```

## M. Models & model selection

The dropdown is defined in one place — `AVAILABLE_MODELS` in
[backend/analyzer.py](backend/analyzer.py):

`gemini-3.8-flash` (newest) · `gemini-3.7-flash` · `gemini-3.6-flash` ·
**`gemini-3.5-flash` (default)** · `gemini-3.5-flash-lite` (fastest/cheapest) ·
`gemini-3.1-flash-lite` (older/lighter).

- The user picks a model per request (analyze and Q&A each take a `model`); an
  unknown model is rejected with HTTP 400 (`resolve_model`).
- This list is just the menu the app offers — whether a given model actually
  answers depends on the API key's access. Lighter "lite" models are good advice
  to give when a heavier model is overloaded. *Example:* if `gemini-3.8-flash`
  keeps returning 503/overload, switch the dropdown to `gemini-3.5-flash-lite` —
  faster and far less likely to be throttled, at some cost to depth.
- `GET /api/models` feeds the dropdown; `GET /api/health` reports whether a key is
  configured, the default model, and how many videos are loaded.

## N. The AI prompt — what Gemini is actually told ([Prompt.md](Prompt.md))

- **Single source of truth for AI behavior**, written in the **RICE POT** framework
  (Role · Instructions · Context · Examples · Parameters · Output · Tone).
  **Editable without a code change** — the backend re-reads it on every request
  (`prompts.reload()`), so I can tune behavior by editing [Prompt.md](Prompt.md)
  and re-running. Keep the `<!-- BEGIN/END -->` markers and the JSON keys intact —
  the UI renders against those keys.
- Delivered in **three parts**: `SYSTEM` (role + tone + hard anti-hallucination
  rules, sent as `system_instruction`), `ANALYSIS` (the task + full JSON schema,
  sent with the video), `QA` (compact prompt for follow-up questions).
- **Anti-hallucination is the highest-priority rule** and overrides even user
  custom instructions: observe never invent, down-rank when unsure, never
  fabricate timestamps, `[inaudible]` for unclear speech, don't infer identity/
  intent/brand. This is the core reason to trust the outputs as *review-grade*.

## O. The analysis output — the dimensions the AI returns

One strict JSON object per video (schema in [Prompt.md](Prompt.md), §O of that
file). Dimensions: `video_overview`, `categorization` (primary category, tags,
maturity rating, sensitive content), `scenes`, `objects`, `on_screen_text` (OCR),
`people`, `logos_brands`, `speech_audio` (transcript + non-speech + music),
`abusive_language`, `pii_exposure`, `caption_subtitle_accuracy`, `accessibility`,
`audio_video_alignment`, `key_moments`, `timeline`, `sentiment_timeline`,
`validation`, `custom_findings`, `limitations_confidence`.

**`caption_subtitle_accuracy`** (Phase 4A) — when the video has burned-in
captions/subtitles, the model compares them against the spoken transcript and
flags wording mismatches, missing/extra captions, out-of-sync spans, misspellings
and untranslated spans — each with a `spoken` vs `caption` pair, severity and
timestamp — plus `captions_present`, `coverage` and `overall_accuracy`. Only
assessed when captions are actually present.

**`accessibility`** (Phase 4B) — flags accessibility barriers: low-contrast or
unreadable text, text over busy backgrounds, speech without captions, and
audio-only or colour-only information (type, severity, timestamp, recommendation),
plus `captioning` coverage and an `overall_rating`. **Flashing/strobe risk is
deliberately not evaluated** — the report shows a static caveat; it would need
frame decoding, not the model. Contrast is judged qualitatively, never as invented
ratios.

**The 14 standard QA checks** (each `pass`/`fail`/`n_a`) inside `validation.checks`:
`has_audio`, `has_speech`, `has_music`, `readable_onscreen_text`,
`no_black_or_blank_frames`, `no_freeze_frames`, `audio_video_in_sync`,
`audio_matches_video`, `no_obvious_quality_issues`, `no_abusive_language`,
`no_pii_exposure`, `captions_accurate`, `no_accessibility_issues`, `brand_safe`.

> The schema is a **contract**: renamed/missing/extra keys break the report. If I
> add a dimension I must update both [Prompt.md](Prompt.md) and the renderer in
> [index.html](backend/static/index.html).

## P. The scorecard — exactly how the 0–100 grade is computed

**Deterministic, computed in the browser** (`computeScorecard` in
[index.html](backend/static/index.html)) from the AI's JSON — **no AI in the
scoring itself**, so it's reproducible and explainable. Starts at **100**, then
deducts:

| Source | Deduction |
|---|---|
| Content flag (`validation.content_flags`) | high −15 · medium −8 · low −3 (−5 if severity unknown) |
| Abusive-language instance | high −15 · medium −8 · low −3 (−8 default) |
| PII-exposure instance | high −15 · medium −8 · low −3 (−8 default) |
| Audio↔video mismatch | high −10 · medium −5 · low −2 (−5 default) |
| Overall `audio_video_alignment.match == "mismatch"` | −10 |
| Each technical-quality issue | −5 |
| Caption/subtitle issue (Phase 4A) | high −6 · medium −3 · low −1 (−2 default) |
| Accessibility barrier (Phase 4B) | high −6 · medium −3 · low −1 (−2 default) |

Then clamped to 0–100. **Verdict bands:** ≥90 **Pass** · ≥70 **Pass with
warnings** · ≥50 **Needs review** · else **Fail**.

**De-duplication:** the same issue logged twice (e.g. one profanity captured in
both speech *and* the burned-in subtitle, or a content flag that just mirrors the
abusive-language signal) is penalized **once** — keyed by category/timestamp/
severity. This is why the README notes "nothing is counted twice."

**Worked example.** A video with: one *medium* violence content flag (−8), one
*high* abusive-language instance (−15), one *low* PII exposure — a visible email
(−3), and one technical freeze-frame issue (−5):

```
100 − 8 − 15 − 3 − 5 = 69  →  verdict "Needs review" (50–69 band)
```

If that same profanity also appeared in the burned-in subtitle, it would **not**
deduct again (de-dup), so the score stays 69, not 54.

## Q. Reliability & safety mechanisms (important — I should know these)

- **Low temperature** (0.2, dropping to 0.1 on retry) keeps answers grounded.
- **Self-healing JSON** (`analyze`, up to 3 attempts): if the model returns
  unparseable JSON (common under overload), it re-prompts "valid JSON only" with a
  lower temperature and retries. The parser also tolerates ```` ``` ```` fences,
  preamble/epilogue, trailing commas, and **truncation** (it balances unclosed
  strings/brackets) so a partial-but-useful result still renders.

  *Example:* the model wraps its reply in a ```` ```json ```` fence and leaves a
  trailing comma and an unclosed brace because the output was cut off mid-stream,
  e.g. `{"scenes": [{"title": "Intro"}],` → the parser strips the fence, removes
  the trailing comma, closes the open bracket and brace, and still returns usable
  JSON instead of failing outright.
- **Transient-error retry** (`_generate`, up to 4 attempts, exponential backoff):
  distinguishes **rate-limit (429)** from **overload (5xx)** from other errors, and
  surfaces a clear message (e.g. "try a lighter model") rather than a raw stack.
- **Safety filters are deliberately relaxed** (`GEMINI_SAFETY_THRESHOLD`, default
  `BLOCK_NONE`, across hate/dangerous/harassment/sexually-explicit). **Why it
  matters:** this is a *validation* tool, so it must **describe and flag** violence,
  nudity, profanity, etc. rather than refuse them. If someone asks "does it refuse
  adult/violent content?" the answer is **no, by design — it analyzes and flags
  it.** I can tighten this via the env var if a client needs stricter behavior.

## R. Deployment & the ffprobe dependency ([DEPLOYMENT.md](DEPLOYMENT.md))

- Stack: **Python 3.12**, FastAPI + uvicorn; deps in
  [requirements.txt](requirements.txt) (`fastapi`, `uvicorn`, `python-multipart`,
  `python-dotenv`, `google-genai`). Run: `uvicorn main:app --app-dir backend`.
- **`ffprobe` is a system binary, not a pip package** — it must exist on the host.
  Resolved in order: `FFPROBE_PATH` → system `PATH` → optional `static-ffmpeg`
  package. **If absent, the technical/device/platform section is skipped with a
  note; everything else still works.**
- Local: `winget install Gyan.FFmpeg` (Windows) / `brew install ffmpeg` (mac) /
  `apt-get install ffmpeg` (Debian).
- **Render:** the native Python runtime can't `apt install`, so ffmpeg needs
  **Docker** (recommended; a [Dockerfile](Dockerfile) is in the repo) **or** the
  `static-ffmpeg` pip package (first run after a restart is slower). The shipped
  [render.yaml](render.yaml) stays on `runtime: python`, so current prod has **no
  ffmpeg** until I flip it to Docker.

## S. API endpoints reference

| Method + path | Purpose |
|---|---|
| `GET /api/health` | Key configured? default model? videos loaded? |
| `GET /api/models` | Model dropdown options + default |
| `POST /api/analyze` | Upload 1+ videos (`files`, `custom_instructions`, `model`) → analysis + ffprobe results |
| `POST /api/ask` | Ask a question about analyzed `video_ids` (uses context cache) |
| `DELETE /api/videos/{video_id}` | Purge one video from Gemini + registry + its cache |
| `DELETE /api/videos` | Purge all videos |
| `GET /` + static mount | The single-page UI |

## T. State & persistence (know this — it trips people up)

- **No database.** Analyzed videos live in an **in-memory dict** (`VIDEOS` in
  [main.py](backend/main.py)); **a server restart clears everything** — results and
  the ability to ask follow-ups both vanish. Good for a POC, not durable.
- The **local temp copy** of each upload is deleted right after analysis.
- The **Gemini-side copy** persists for follow-up Q&A and auto-expires ~48h, or can
  be purged on demand (§E).
- **Nothing is written to disk** by the app beyond transient temp files.

## U. Glossary (plain-language — so no term catches me out)

- **Codec** — *how* the video/audio stream is compressed. Video: `h264` (most
  compatible), `hevc`/H.265 (efficient, patent-encumbered), `vp9`, `av1` (newest,
  royalty-free), `mpeg4`. The single biggest factor in "will it play."
- **Container** — the *file wrapper* that holds the streams: `mp4`, `mov`, `mkv`,
  `webm`, `avi`. The extension usually (not always) reflects it. A device can
  support a codec but not the container it's wrapped in.
- **Remux** — repackage streams into a different container **without re-encoding** —
  fast and lossless (e.g. MKV→MP4). This is what the "likely (needs remux)" device
  verdict means.
- **Transcode** — **re-encode** to a different codec — slow and lossy; needed when a
  codec itself is unsupported.
- **Resolution** — pixel dimensions (1920×1080 = 1080p). **Aspect ratio** — shape
  (16:9 landscape, 9:16 portrait, 1:1 square). **FPS** — frames per second.
- **Bitrate** — data per second; roughly, quality/size. **Profile/Level** — a
  codec's feature/complexity tier (e.g. H.264 High L4.2) that sets ceilings a
  device may not meet even when the codec "matches."
- **Bit depth / HDR** — 8-bit vs 10-bit color + high-dynamic-range; newer targets
  only. **Pixel format** — e.g. `yuv420p` (8-bit), `yuv420p10le` (10-bit).
- **Faststart / `moov` atom** — whether an MP4 can start playing before full
  download (streamable). **GOP / keyframe interval** — spacing of full frames;
  matters for streaming. **VFR/CFR** — variable vs constant frame rate.
- **PII** — personally identifiable / sensitive info (faces, plates, emails,
  phone/card/ID numbers, passwords, private screens).

---

## Quick cheat-sheet — "if someone asks X"

- *"Does it play the video on a real device?"* → No. ffprobe reads headers; it's a
  pre-flight gate, not on-device testing.
- *"How does it decide device compatibility?"* → Codec + container vs. a per-device
  table (resolution/aspect are platform-readiness, not device).
- *"Where do our videos go?"* → Local temp (deleted) + Google Gemini (~48h,
  purgeable). ffprobe is fully local.
- *"Does each follow-up question re-analyze / cost more?"* → No. Q&A is text-first:
  it answers from the stored analysis JSON, never re-sending the video — fast and
  cheap, but limited to what the analysis captured.
- *"Does it refuse violent/adult content?"* → No, by design — it flags and
  describes it (`BLOCK_NONE`).
- *"Is the score AI or deterministic?"* → Deterministic browser math from the AI's
  JSON; starts at 100, documented deductions, reproducible.
- *"Can I change what the AI looks for?"* → Yes, edit [Prompt.md](Prompt.md); no
  code change, picked up on the next request.
- *"Is it production-ready?"* → No — POC: in-memory state, no auth, Gemini-side
  retention and ffmpeg-on-Render still to wire for production.
