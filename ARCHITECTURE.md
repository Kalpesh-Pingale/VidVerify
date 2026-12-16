# 🏗️ VidVerify — Architecture

High-level design of the app: the components, how a request flows through them,
what state exists, and where to change things. For the full feature-by-feature
reference (config, scorecard math, prompt, glossary, cheat-sheet) see
[OWNERS-GUIDE.md](OWNERS-GUIDE.md); for features see [FEATURES.md](FEATURES.md)
and for plans [ROADMAP.md](ROADMAP.md).

---

## 1. The core idea — two independent engines

Every uploaded video is analyzed on **two separate tracks** that never depend on
each other. This split is the most important thing to understand about the design.

| Track | Engine | Nature | Can fail independently? |
|---|---|---|---|
| **Technical** — container, codec, resolution, platform-readiness, device compatibility | `ffprobe` (local binary) | **Deterministic** — reads file headers, no AI | Yes — if ffprobe is missing, this section is skipped; AI track still runs |
| **Content** — scenes, transcript, OCR, PII, abusive language, categorization, QA checks | Google **Gemini** (cloud AI) | **Probabilistic** — review-grade | Yes — if the key/quota fails, the ffprobe track still returns |

The browser then computes a **deterministic scorecard** from the Gemini JSON. So
the trust model is layered: ffprobe facts and the scorecard are reproducible;
Gemini output is review-grade. (See OWNERS-GUIDE §C and §P.)

---

## 2. Components

```
VidVerify/
├── Prompt.md              # The entire AI prompt (SYSTEM + ANALYSIS + QA), editable w/o code change
├── ARCHITECTURE.md        # This file
├── OWNERS-GUIDE.md        # Owner's Q&A + full technical reference
├── FEATURES.md            # Feature descriptions + examples
├── ROADMAP.md             # Implemented + planned phases
├── DEPLOYMENT.md          # ffprobe/ffmpeg dependency + Render/Docker
├── Dockerfile             # Image with ffmpeg baked in (for production)
├── render.yaml            # Render blueprint (currently runtime: python)
├── requirements.txt       # fastapi, uvicorn, python-multipart, python-dotenv, google-genai
└── backend/
    ├── main.py            # FastAPI server: endpoints, uploads, temp files, in-memory registry
    ├── analyzer.py        # Gemini engine: upload, analysis, Q&A, context cache, retries, JSON self-heal
    ├── mediaprobe.py      # ffprobe engine: metadata, platform-readiness, device compatibility
    └── static/
        └── index.html     # Single-page UI + the scorecard math (runs in the browser)
```

**Who owns what:**

- **[backend/main.py](backend/main.py)** — the only web layer. Defines the HTTP
  endpoints, enforces the upload allow-list + size cap, writes/deletes the temp
  file, calls both engines, holds the in-memory `VIDEOS` registry, and wires Q&A
  context caching. Knows nothing about *how* analysis works.
- **[backend/analyzer.py](backend/analyzer.py)** — all Gemini interaction: uploading
  to the Files API, running the structured analysis, answering questions, creating/
  reusing context caches, retry-with-backoff, JSON self-heal, safety settings, and
  the model list. The only module that talks to the cloud.
- **[backend/mediaprobe.py](backend/mediaprobe.py)** — all ffprobe interaction:
  locating the binary, running it, parsing metadata, and the platform/device
  tables. Pure local computation; never touches the network or AI.
- **[Prompt.md](Prompt.md)** — the AI's behavior, as editable text (RICE POT). The
  backend re-reads it on every request, so prompt changes need no restart.
- **[backend/static/index.html](backend/static/index.html)** — the entire frontend
  in one file: upload UI, model dropdown, report rendering, timestamp seeking, PDF
  export, Q&A, and `computeScorecard()` (the scorecard is computed client-side).

---

## 3. Data flow — analyze

```
Browser (index.html)
  │  POST /api/analyze   (multipart: files[], model, custom_instructions)
  ▼
FastAPI  (main.py)
  │  1. validate extension (ALLOWED_EXT) + stream to temp dir, enforce MAX_UPLOAD_MB
  │
  ├─ 2. mediaprobe.analyze_media(path)
  │        └─► ffprobe  (local subprocess, no network)
  │              └─► metadata + platform_readiness[] + device_compatibility[]
  │
  ├─ 3. analyzer.upload_and_wait(path)  ─────►  Gemini Files API (upload, wait ACTIVE)
  │
  ├─ 4. analyzer.analyze(gemini_file)   ─────►  Gemini generate_content
  │        └─ self-heal JSON (≤3 tries) + transient retry (≤4, backoff)
  │              └─► analysis JSON (strict schema)
  │
  ├─ 5. VIDEOS[video_id] = { gemini_name, filename, analysis }   (in-memory)
  └─ 6. delete temp dir (finally)
  │
  │  response: { video_id, analysis, media_technical, model }
  ▼
Browser
     └─ render report sections  +  computeScorecard(analysis)  →  0–100 grade
```

Key points:
- The **local temp copy is always deleted** (step 6, `finally`), even on error.
- ffprobe (step 2) and Gemini (steps 3–4) are independent: either can be skipped/
  fail without stopping the other.
- Only the **Gemini-side copy** persists (for Q&A), auto-expiring ~48h or purged
  on demand.

## 4. Data flow — ask (follow-up Q&A, text-first)

```
Browser  ──  POST /api/ask  { video_ids[], question, model }
  ▼
FastAPI  (main.py)
  ├─ look up VIDEOS[id].analysis  (the stored analysis JSON — NOT the video)
  └─ analyzer.ask_text([(label, analysis), ...], question, model)
         └─ build a text prompt = analysis JSON (grounding) + question  [QA_TEXT]
                └─► Gemini generate_content (text only) → plain-text answer
  ▼
response: { answer, model }
```

Q&A is **text-first**: it answers from each video's already-produced analysis JSON,
so the heavy video is **never re-sent** — fast and cheap, and it works even after
the Gemini file is purged/expired (the analysis lives in memory). Trade-off:
answers are limited to what the analysis captured. The older video-grounded path
(`ask` + Gemini context caching) is retained in `analyzer.py` for a possible future
"re-examine video" toggle, but explicit caching 404s on some models (e.g.
`gemini-3.8-flash`), which is why text-first is the default. (See OWNERS-GUIDE §G.)

---

## 5. State & storage

- **No database.** Analyzed videos live only in the in-memory `VIDEOS` dict in
  [main.py](backend/main.py). **A server restart wipes it** — results and the
  ability to ask follow-ups both disappear.
- **Local disk:** only transient per-request temp files, deleted immediately after
  analysis. Nothing else is written.
- **Gemini Files API:** holds the uploaded copy for ~48h (for Q&A), or until an
  explicit `DELETE /api/videos[...]` purge.
- **Context caches:** in-memory map `(video set, model) → cache name`, invalidated
  when a video is purged.

Implication: VidVerify is a **stateless-ish single instance** — fine for a POC,
but horizontal scaling or durability would need shared storage (DB + object store)
to replace the in-memory registry.

---

## 6. External dependencies

- **Google Gemini API** (`google-genai` SDK) — the only external service. Needs
  `GEMINI_API_KEY`. Carries the cost and rate limits; video is token-heavy.
- **ffprobe** (from **ffmpeg**) — a **system binary**, not a pip package. Resolved
  via `FFPROBE_PATH` → `PATH` → optional `static-ffmpeg`. Absent ⇒ technical track
  is skipped gracefully. On Render this needs Docker or `static-ffmpeg`
  ([DEPLOYMENT.md](DEPLOYMENT.md)).
- **FastAPI + uvicorn** — the web server. Serves both the API and the single HTML
  page, so there is **no separate frontend deploy**.

---

## 7. Where to change what

| To change… | Edit… | Restart needed? |
|---|---|---|
| What the AI reports / how it behaves | [Prompt.md](Prompt.md) | No (re-read each request) |
| The report layout or the scorecard math | [backend/static/index.html](backend/static/index.html) | No (just reload the page) |
| Device support tables / platform specs | `DEVICE_TARGETS` / `PLATFORM_PRESETS` in [backend/mediaprobe.py](backend/mediaprobe.py) | Yes |
| Model dropdown options / default | `AVAILABLE_MODELS` in [backend/analyzer.py](backend/analyzer.py) | Yes |
| Upload limit, allowed types, endpoints | [backend/main.py](backend/main.py) | Yes |
| Config (key, model, safety, cache TTL, size) | `.env` (see OWNERS-GUIDE §L) | Yes |

> If you add or rename a top-level key in the analysis schema, change it in **both**
> [Prompt.md](Prompt.md) (the contract) and [index.html](backend/static/index.html)
> (the renderer) — they must stay in sync or the report breaks.

---

## 8. Design decisions & trade-offs

- **Two independent engines** — deterministic facts (ffprobe) are kept strictly
  apart from AI judgment (Gemini) so technical verdicts are reproducible and never
  hallucinated, and each degrades without taking down the other.
- **Prompt as editable Markdown** — behavior changes need no code change or
  restart; [Prompt.md](Prompt.md) doubles as something you can paste into AI Studio.
- **Scorecard in the browser** — the grade is deterministic math over the AI JSON,
  so it's reproducible, explainable, and adds zero AI cost/variability.
- **In-memory registry, single instance** — simplest thing that supports Q&A;
  explicitly a POC trade-off against durability and horizontal scale.
- **Relaxed safety threshold (`BLOCK_NONE`)** — a *validation* tool must describe
  and flag sensitive content, not refuse it; configurable if a client needs stricter
  behavior.
- **Resilience built into the Gemini layer** — JSON self-heal + transient-error
  retry with backoff absorb the model's real-world failure modes (truncation,
  overload) instead of surfacing raw errors.
