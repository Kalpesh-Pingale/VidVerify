FROM python:3.12-slim

# System dependency: ffmpeg (this package also provides ffprobe), used by the
# Phase 3 platform-readiness / device-compatibility checks. See DEPLOYMENT.md.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first so this layer is cached unless requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the app.
COPY . .

# Render (and most hosts) inject $PORT at runtime; default to 8000 locally.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --app-dir backend"]
