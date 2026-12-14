# 🚀 Deployment & the ffmpeg / ffprobe dependency

The Phase 3 features — **platform-readiness** and **device playback
compatibility** — read the video's real container/codec metadata with
**`ffprobe`** (part of **ffmpeg**). `ffprobe` is a **system binary, not a pip
package**, so it has to be present wherever the app runs. This file explains how
to provide it locally and on Render.

> If `ffprobe` is missing, the app still runs — it just skips the
> platform/device section and shows a "ffprobe not available" note. Everything
> else (the Gemini analysis, scorecard, PII, etc.) is unaffected.

The code finds `ffprobe` in this order:
1. the `FFPROBE_PATH` environment variable (an absolute path to the binary), then
2. `ffprobe` on the system `PATH`, then
3. the optional `static-ffmpeg` pip package, if installed.

---

## Local development (Windows)

Install ffmpeg (it bundles `ffprobe`), then open a **fresh** terminal so `PATH`
refreshes:

```powershell
winget install Gyan.FFmpeg
# or:  choco install ffmpeg
ffprobe -version        # verify
```

Prefer not to touch `PATH`? Download a static build from
<https://www.gyan.dev/ffmpeg/builds/>, unzip it, and point the app at it:

```
# in .env
FFPROBE_PATH=C:\tools\ffmpeg\bin\ffprobe.exe
```

macOS: `brew install ffmpeg` · Debian/Ubuntu: `sudo apt-get install -y ffmpeg`.

---

## Deploying on Render

The current [`render.yaml`](render.yaml) uses Render's native **`runtime:
python`**, which **cannot** install system packages (no root / no `apt`), so it
will **not** provide ffmpeg on its own. Pick one of the two options below.

### Option A — Docker (recommended)

A **Docker image** is a self-contained snapshot of an OS + your app + every
dependency, built from a recipe called a **Dockerfile**. Instead of Render's
prebuilt Python environment, Render builds *your* image, so you control
everything — including installing ffmpeg with plain `apt`. ffmpeg is baked into
the image, so it is always present and fast (no per-restart download).

A ready-to-use [`Dockerfile`](Dockerfile) is already in the repo:

```dockerfile
FROM python:3.12-slim

# System dependency: ffmpeg (this package also provides ffprobe)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first so this layer is cached unless requirements change
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the app
COPY . .

# Render injects $PORT at runtime
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --app-dir backend"]
```

To make Render use it, switch the service to the Docker runtime in `render.yaml`:

```yaml
services:
  - type: web
    name: vidverify
    runtime: docker            # was: python
    dockerfilePath: ./Dockerfile
    plan: free
    region: oregon
    envVars:
      - key: GEMINI_API_KEY
        sync: false
      - key: MAX_UPLOAD_MB
        value: "500"
```

With Docker you drop `buildCommand`, `startCommand` and `PYTHON_VERSION` — the
Dockerfile handles all three. Then commit and push; Render rebuilds the image
(running `apt-get install ffmpeg` during the build) and redeploys.

> **The repo ships the Dockerfile but keeps `render.yaml` on `runtime: python`,
> so your current deployment is unchanged.** Flip `render.yaml` to Docker only
> when you want ffmpeg in production.

**Build it locally to test (optional):**
```powershell
docker build -t vidverify .
docker run -p 8000:8000 -e GEMINI_API_KEY=your_key vidverify
# open http://localhost:8000
```

### Option B — `static-ffmpeg` pip package (no Docker)

Add **`static-ffmpeg`** to [`requirements.txt`](requirements.txt); it vendors
static `ffmpeg` **and** `ffprobe` binaries, so no system install is needed and
`render.yaml` stays exactly as it is.

- ✅ No Docker, no `render.yaml` change; works locally and on Render identically.
- ⚠️ It fetches the binary (tens of MB) on first use. On Render's free-tier
  ephemeral disk that re-downloads after a restart, so the **first** analysis
  after a restart is slower.

---

## Recommendation

Use **Option A (Docker)** for production: ffmpeg is a genuine system dependency,
and baking it into the image is the reliable, standard approach with no
per-restart download surprises. Use **Option B** if you want the absolute minimum
change and can tolerate the occasional cold-start download.
