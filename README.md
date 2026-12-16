# 🎬 Video Analysis & Validation

Upload one or more videos and get an AI-generated, timestamp-anchored analysis:
scenes & scene changes, objects, on-screen text (OCR), people, logos/brands,
speech transcript, non-speech audio, abusive/offensive language, PII exposure,
caption/subtitle accuracy, an accessibility audit, key moments, sentiment over
time, and a QA/validation pass (technical quality, content flags, pass/fail
checks) topped with an overall scorecard. It also runs **deterministic**
(ffprobe, no AI) **platform-readiness** and **device-playback compatibility**
checks on the file itself. You can then **ask free-form questions** about the
video(s) — including comparisons across multiple videos.

**Key features:**
- **Full video analysis** — scenes, objects, OCR, people, logos, speech
  transcript, key moments and sentiment, all anchored to clickable timestamps.
- **Video category** — classifies each video (Sports, News, Film, Crime, …) with
  a maturity rating and sensitive-content flags (violence, nudity, …).
- **Audio↔video relevance check** — verifies the audio actually fits the visuals
  (e.g. commentary for a match vs. mismatched/overdubbed audio), flagging
  timestamped mismatches — useful for spotting edited or misleading content.
- **Abusive / offensive language detection** — scans both the speech and the
  on-screen text for profanity, slurs, hate speech, threats and insults, flagging
  each with a verbatim quote, category, target, severity and timestamp.
- **PII / sensitive-info detection** — flags exposed faces, license plates,
  emails, phone numbers, addresses, card/ID numbers, passwords and private
  screens, each with a severity and a redaction recommendation.
- **Caption / subtitle accuracy** — compares burned-in captions/subtitles against
  the spoken transcript and flags wording mismatches, missing/extra captions,
  out-of-sync spans, misspellings and untranslated spans.
- **Accessibility audit** — flags low-contrast or unreadable text, speech without
  captions, and audio-only or colour-only information. *(Flashing/strobe risk is
  deliberately not evaluated — it needs frame decoding, not the model.)*
- **Platform-readiness check** — **deterministic** (ffprobe, no AI): validates the
  file's aspect ratio, duration, resolution, codec and container against presets
  for Instagram Reels/Feed, TikTok, YouTube, YouTube Shorts and X (pass/warn/fail).
- **Device playback compatibility** — **deterministic** (ffprobe, no AI): checks
  the container + codec against support tables for common targets (iPhone/iPad,
  Android, Windows, macOS, Roku, Fire TV, Apple TV, Chromecast, smart TVs, Xbox,
  PlayStation, universal web) → supported / likely (needs remux) / unsupported.
- **Validation scorecard** — a deterministic 0–100 score and a pass / warn / fail
  verdict at the top of each report, listing the reason behind every deduction.
- **QA / validation** — technical-quality and 14 pass/fail checks (including
  `no_abusive_language`, `no_pii_exposure`, `captions_accurate` and
  `no_accessibility_issues`).
- **Interactive Q&A** across one or more analyzed videos — fast, text-first
  (answers from the stored analysis, so the video isn't re-sent each question).
- **Model picker + PDF export** — choose the Gemini model per request, and
  download a clean PDF report of the results for future reference.

> 📖 See **[FEATURES.md](FEATURES.md)** for detailed descriptions and examples of
> every feature, and **[ROADMAP.md](ROADMAP.md)** for what's implemented today and
> what's planned next.

Powered by **Google Gemini** (native video + audio understanding) with a
**FastAPI** backend and a single self-contained HTML page. The analysis prompt
([`Prompt.md`](Prompt.md)) is written with the **RICE POT** framework and hardened
anti-hallucination rules so the model reports only what it can actually see/hear.
You **pick the Gemini model from a dropdown** right on the page, and can
**download the results as a PDF**.

```
VidVerify/
├── Prompt.md                 # Master analysis + Q&A prompt (edit to change AI behavior)
├── requirements.txt
├── .env.example              # Copy to .env and add your GEMINI_API_KEY
├── .gitignore                # Ignores .env, .venv, and sample videos
├── README.md
├── samples/                  # Put your own test videos here (git-ignored; not committed)
└── backend/
    ├── main.py               # FastAPI app: /api/analyze, /api/ask, /api/videos (purge), serves the UI
    ├── analyzer.py           # Gemini: upload, structured analysis, Q&A, context cache; model list
    ├── mediaprobe.py         # ffprobe engine: metadata + platform-readiness + device compatibility
    └── static/
        └── index.html        # Upload UI, model picker, category/audio-relevance, PDF export, Q&A
```

> 🏗️ For the design — the two engines (ffprobe vs. Gemini), data-flow diagrams,
> and where to change what — see **[ARCHITECTURE.md](ARCHITECTURE.md)**, and
> **[OWNERS-GUIDE.md](OWNERS-GUIDE.md)** for the full owner's reference + team Q&A.

## Setup

From this folder (`video_validation/`), run each line separately. Note: in
**Windows PowerShell, `&&` does not work** — don't chain commands with it.

**Windows — PowerShell:**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1          # NOTE: the .ps1 script, not bare "activate"
pip install -r requirements.txt
copy .env.example .env              # then edit .env and set GEMINI_API_KEY=...
```

**Windows — cmd.exe:**
```bat
python -m venv .venv
.venv\Scripts\activate.bat
pip install -r requirements.txt
copy .env.example .env
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Get a free Gemini API key at https://aistudio.google.com/apikey and put it in
`.env` as `GEMINI_API_KEY=...`.

> If PowerShell ever refuses to run `Activate.ps1` with a "running scripts is
> disabled" error, allow it for the current session only:
> `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

## Run

**Activate the virtual environment first, in the same terminal** — otherwise the
system Python runs instead of the venv and you get
`ImportError: cannot import name 'genai' from 'google'`.

**Windows — PowerShell** (run from the project root, `VidVerify\`):
```powershell
.\.venv\Scripts\Activate.ps1        # your prompt should now show (.venv)
cd backend
uvicorn main:app --reload --port 8000
```
> Blocked with "running scripts is disabled on this system"? Allow it for this
> session: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

**macOS / Linux:**
```bash
source .venv/bin/activate
cd backend
uvicorn main:app --reload --port 8000
```

> Don't want to activate? Call the venv's interpreter directly from `backend/`:
> `..\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000`
> (Windows) / `../.venv/bin/python -m uvicorn main:app --reload --port 8000`
> (macOS/Linux).

Open **http://localhost:8000** → choose videos → pick a **model** (optional) →
**Analyze** → explore the results → ask questions.

## How it works

1. Each uploaded file is read **locally by `ffprobe`** (no AI) for its real
   container/codec metadata → the deterministic platform-readiness and
   device-compatibility checks — then sent to Gemini's **Files API** for the AI
   analysis. The two tracks are independent: if `ffprobe` is missing, those checks
   are skipped and everything else still runs.
2. The **master prompt** (`Prompt.md`) asks Gemini for one strict JSON object
   covering every analysis dimension; the UI renders it into sections.
3. The **model dropdown** lets you choose which Gemini model runs the analysis
   and Q&A. If one returns a busy/overloaded error, pick a lighter model (e.g.
   `gemini-3.5-flash-lite`) and run again — the backend also auto-retries
   transient overloads with exponential backoff before surfacing an error.
4. Clicking any **timestamp** seeks the in-browser video player to that moment.
5. **Q&A** is **text-first**: follow-up questions are answered from each video's
   already-produced analysis (the video isn't re-sent), so they're fast and cheap;
   select multiple videos to compare them. *(Answers are limited to what the
   analysis captured — re-analyze for a fresh look at the footage.)*
6. **Download PDF** turns the on-screen results into a clean, print-friendly
   report (done in the browser — no server round-trip).

The backend is also hardened for real-world use: it recovers from malformed/
truncated JSON the model can emit under load, **self-heals** by re-asking for
valid JSON, distinguishes a **rate-limit/quota (429)** error from genuine model
**overload** (and tells you which), and relaxes safety filters so sensitive
content can be *described and flagged* rather than refused.

## Customizing

- **Change what the AI reports** — edit `Prompt.md`. The backend re-reads it on
  every request, so no restart is needed. The JSON schema in that file is the
  contract the UI renders against; if you add/rename top-level keys, update
  `static/index.html` accordingly.
- **Model** — pick the model from the **dropdown on the page** (per request, no
  restart). This is the easiest fix when a model is busy/overloaded: just choose
  another (e.g. `gemini-3.5-flash-lite`, which is lighter) and re-run. The
  `GEMINI_MODEL` value in `.env` sets which model is **pre-selected** (default
  `gemini-3.5-flash`). The dropdown list lives in `backend/analyzer.py`
  (`AVAILABLE_MODELS`) — the server exposes it at `GET /api/models`. Note:
  `gemini-2.5-*` is retired for new API keys.
- **Upload limit** — set `MAX_UPLOAD_MB` in `.env` (default 500).
- **Safety filters** — `GEMINI_SAFETY_THRESHOLD` (default `BLOCK_NONE`) lets this
  analysis tool describe/flag sensitive content instead of refusing it. Set a
  stricter value (e.g. `BLOCK_ONLY_HIGH`) if you prefer.
- **Output cap** — `GEMINI_MAX_OUTPUT_TOKENS` is optional; raise it only if long
  videos produce truncated JSON (leave unset to use the model's default).

## Deploy (public URL)

The app serves both the API and the web page, so a **single** always-on Python
host runs everything — no separate frontend/Vercel deploy. A `render.yaml`
blueprint is included for [Render](https://render.com):

1. Push this repo to GitHub (already done).
2. In Render (signed in): **New + → Blueprint** → select `Kalpesh-Pingale/VidVerify`.
3. Render reads `render.yaml` and pre-fills the build/start commands.
4. When prompted, paste your **`GEMINI_API_KEY`** (kept out of git via `sync: false`).
5. **Apply** → you get a public HTTPS URL like `https://vidverify.onrender.com`.

> Free tier sleeps after ~15 min idle (first request then takes ~30–60s to wake).
> Railway and Fly.io work the same way if you prefer them. Vercel is **not**
> suitable for the backend: serverless caps the request body at ~4.5 MB (breaks
> video uploads), has short execution timeouts, and loses the in-memory video
> registry between calls.

> **Platform & device-compatibility checks need `ffprobe` (ffmpeg).** It's a
> system binary, so Render's native `python` runtime won't provide it — see
> [DEPLOYMENT.md](DEPLOYMENT.md) for the Docker image (recommended) or the
> `static-ffmpeg` pip option, plus local install. Without it the app still runs
> and just skips those checks.

## Free-tier quota & video length

Video is **very token-heavy** (a video counts as many tokens per second), so the
**free** Gemini tier's per-minute / per-day limits are easy to exhaust — a long
clip can trip a `429` (rate-limit/quota) error in a single request. The app now
reports this clearly and distinguishes it from a model being overloaded.

- **For a quick/free POC: use short clips (~15–30 seconds).** This stays under the
  free limits at full quality and is the fastest way to see the pipeline work.
  (Tested working on a ~30s, ~12 MB movie clip.)
- **For full-length videos:** enable **billing** on your key at
  [aistudio.google.com](https://aistudio.google.com/) (pay-as-you-go; Flash models
  cost cents) or use **Vertex AI** — both raise the limits well beyond the free tier.
- `429` quota errors are **per project/API key**, so switching models in the
  dropdown will **not** help; wait, shorten the video, or raise your limits.

## Notes & limits

- Gemini samples video frames (≈1 fps by default) and processes the audio track,
  so very fast events between sampled frames may be missed. The prompt instructs
  the model to flag uncertainty rather than guess.
- Uploaded files live on Gemini's Files API for ~48h; the in-memory video
  registry is cleared when you restart the server.
- Supported inputs: mp4, mov, webm, mkv, avi, m4v, mpeg, mpg, 3gp, flv, wmv.
- The `samples/` folder is a convenience spot for your own test clips. It is
  **git-ignored**, so videos there are never committed — upload them through the
  web UI as usual.
