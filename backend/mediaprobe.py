"""Deterministic media technical analysis via ffprobe (Phase 3).

Reads the uploaded file's REAL container/codec/encoding metadata with `ffprobe`
(no AI / Gemini involved — these are facts about the file), then derives:

  - platform-readiness  — does the file meet Instagram / YouTube / TikTok / X specs?
  - device compatibility — will it play on iOS / Android / Roku / Windows / macOS / web?

If ffprobe is not available (or the file can't be read), `analyze_media` returns
`{"available": False, "note": ...}` so the rest of the app keeps working.

ffprobe is located via, in order: the FFPROBE_PATH env var, the system PATH, then
the optional `static-ffmpeg` pip package. See DEPLOYMENT.md.

NOTE: platform specs and device support tables change over time and vary by
device model. Results say "likely", not "guaranteed". The presets/tables below are
the single place to edit when they change. Each device verdict carries provenance
(`source` / `owner` / `verified` / `lab_verified`): rows are placeholders seeded
from general knowledge until confirmed against the real device lab — see the note
above DEVICE_TARGETS for how to mark a row verified.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from fractions import Fraction
from math import gcd
from typing import Any

# --------------------------------------------------------------------------- #
#  Locating + running ffprobe
# --------------------------------------------------------------------------- #


def ffprobe_path() -> str | None:
    """Resolve the ffprobe binary: FFPROBE_PATH, then PATH, then static-ffmpeg."""
    explicit = (os.getenv("FFPROBE_PATH") or "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit

    found = shutil.which("ffprobe")
    if found:
        return found

    # Optional pip fallback that vendors static binaries.
    try:  # pragma: no cover - only runs if the package is installed
        from static_ffmpeg import run  # type: ignore

        _, ffprobe = run.get_or_fetch_platform_executables_else_raise()
        if ffprobe and os.path.isfile(ffprobe):
            return ffprobe
    except Exception:
        pass
    return None


def _run_ffprobe(path: str, ffprobe: str, timeout: int = 60) -> dict | None:
    cmd = [
        ffprobe, "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", path,
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None
    if out.returncode != 0 or not (out.stdout or "").strip():
        return None
    try:
        return json.loads(out.stdout)
    except json.JSONDecodeError:
        return None


# --------------------------------------------------------------------------- #
#  Metadata extraction
# --------------------------------------------------------------------------- #


def _int_or_none(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _float_or_none(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _parse_fps(r: str | None) -> float | None:
    if not r:
        return None
    try:
        if "/" in str(r):
            f = Fraction(str(r))
            return round(float(f), 3) if f.denominator else None
        return round(float(r), 3)
    except (ValueError, ZeroDivisionError):
        return None


def _gcd_ratio(w: int | None, h: int | None) -> str | None:
    if not w or not h:
        return None
    g = gcd(int(w), int(h))
    return f"{int(w) // g}:{int(h) // g}" if g else None


def _orientation(w: int | None, h: int | None) -> str:
    if not w or not h:
        return "unknown"
    if w > h:
        return "landscape"
    if h > w:
        return "portrait"
    return "square"


def _container_aliases(format_name: str | None) -> set[str]:
    """Turn ffprobe's comma-joined format_name into a set of friendly aliases."""
    tokens = {t for t in (format_name or "").lower().replace(" ", "").split(",") if t}
    if "matroska" in tokens:
        tokens.add("mkv")
    if tokens & {"mov", "mp4", "m4a"}:
        tokens |= {"mp4", "mov", "m4v", "m4a"}
    return tokens


def extract_metadata(probe: dict) -> dict:
    fmt = probe.get("format", {}) or {}
    streams = probe.get("streams", []) or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)

    w = _int_or_none((v or {}).get("width"))
    h = _int_or_none((v or {}).get("height"))

    video = None
    if v:
        video = {
            "codec": (v.get("codec_name") or "").lower() or None,
            "profile": v.get("profile"),
            "level": v.get("level"),
            "width": w,
            "height": h,
            "aspect_ratio": v.get("display_aspect_ratio") or _gcd_ratio(w, h),
            "orientation": _orientation(w, h),
            "fps": _parse_fps(v.get("r_frame_rate")),
            "pixel_format": v.get("pix_fmt"),
            "bit_depth": _int_or_none(v.get("bits_per_raw_sample")),
        }

    audio = None
    if a:
        audio = {
            "codec": (a.get("codec_name") or "").lower() or None,
            "channels": _int_or_none(a.get("channels")),
            "sample_rate": _int_or_none(a.get("sample_rate")),
            "bitrate": _int_or_none(a.get("bit_rate")),
        }

    return {
        "container": fmt.get("format_name"),
        "container_long": fmt.get("format_long_name"),
        "duration_sec": _float_or_none(fmt.get("duration")),
        "size_bytes": _int_or_none(fmt.get("size")),
        "overall_bitrate": _int_or_none(fmt.get("bit_rate")),
        "video": video,
        "audio": audio,
    }


# --------------------------------------------------------------------------- #
#  Platform-readiness
# --------------------------------------------------------------------------- #

# Edit these presets when platform specs change. Durations in seconds.
PLATFORM_PRESETS: list[dict[str, Any]] = [
    {"name": "Instagram Reels", "aspect_ratios": ["9:16"], "max_duration_sec": 90,
     "min_w": 720, "min_h": 1280, "video_codecs": ["h264", "hevc"], "containers": ["mp4", "mov"]},
    {"name": "Instagram Feed", "aspect_ratios": ["1:1", "4:5"], "max_duration_sec": 3600,
     "min_w": 600, "min_h": 600, "video_codecs": ["h264", "hevc"], "containers": ["mp4", "mov"]},
    {"name": "TikTok", "aspect_ratios": ["9:16"], "max_duration_sec": 600,
     "min_w": 720, "min_h": 1280, "video_codecs": ["h264", "hevc"], "containers": ["mp4", "mov"]},
    {"name": "YouTube", "aspect_ratios": None, "max_duration_sec": None,
     "min_w": 426, "min_h": 240,
     "video_codecs": ["h264", "hevc", "vp9", "av1", "mpeg4"],
     "containers": ["mp4", "mov", "webm", "mkv", "avi"]},
    {"name": "YouTube Shorts", "aspect_ratios": ["9:16", "1:1"], "max_duration_sec": 180,
     "min_w": 600, "min_h": 600,
     "video_codecs": ["h264", "hevc", "vp9", "av1"], "containers": ["mp4", "mov", "webm"]},
    {"name": "X (Twitter)", "aspect_ratios": ["16:9", "1:1"], "max_duration_sec": 140,
     "min_w": 320, "min_h": 320, "video_codecs": ["h264"], "containers": ["mp4"]},
]

_ASPECT_TOLERANCE = 0.05  # 5%


def _ratio_value(ar: str) -> float | None:
    if not ar or ":" not in ar:
        return None
    try:
        a, b = ar.split(":")
        a, b = float(a), float(b)
        return a / b if b else None
    except (ValueError, ZeroDivisionError):
        return None


def check_platforms(meta: dict) -> list[dict]:
    v = meta.get("video") or {}
    w, h = v.get("width"), v.get("height")
    ratio = (w / h) if (w and h) else None
    dur = meta.get("duration_sec")
    codec = v.get("codec")
    containers = _container_aliases(meta.get("container"))

    results = []
    for p in PLATFORM_PRESETS:
        checks: list[dict] = []

        def add(ok: bool | None, label: str, detail: str, soft: bool = False) -> None:
            checks.append({"ok": ok, "soft": soft, "label": label, "detail": detail})

        # Aspect ratio (hard)
        if p["aspect_ratios"]:
            if ratio is None:
                add(None, "aspect ratio", "no video stream detected", soft=True)
            else:
                targets = [t for t in (_ratio_value(a) for a in p["aspect_ratios"]) if t]
                ok = any(abs(ratio - t) / t <= _ASPECT_TOLERANCE for t in targets)
                shown = v.get("aspect_ratio") or (f"{w}x{h}" if w and h else "unknown")
                add(ok, "aspect ratio", f"{shown} vs required {', '.join(p['aspect_ratios'])}")

        # Duration (hard)
        if p["max_duration_sec"] and dur is not None:
            add(dur <= p["max_duration_sec"] + 0.5, "duration",
                f"{dur:.0f}s vs max {p['max_duration_sec']}s")

        # Resolution (soft — a warning, not a hard fail)
        if p["min_w"] and w and h:
            long_ok = max(w, h) >= max(p["min_w"], p["min_h"])
            short_ok = min(w, h) >= min(p["min_w"], p["min_h"])
            add(long_ok and short_ok, "resolution",
                f"{w}x{h} vs min {p['min_w']}x{p['min_h']}", soft=True)

        # Video codec (hard)
        if p["video_codecs"] and codec:
            add(codec in p["video_codecs"], "video codec",
                f"{codec} vs allowed {', '.join(p['video_codecs'])}")

        # Container (hard)
        if p["containers"] and containers:
            add(bool(containers & set(p["containers"])), "container",
                f"{meta.get('container')} vs allowed {', '.join(p['containers'])}")

        hard_fail = any(c["ok"] is False and not c["soft"] for c in checks)
        soft_fail = any(c["ok"] is False and c["soft"] for c in checks)
        verdict = "fail" if hard_fail else ("warn" if soft_fail else "pass")
        results.append({"platform": p["name"], "verdict": verdict, "checks": checks})
    return results


# --------------------------------------------------------------------------- #
#  Device playback compatibility
# --------------------------------------------------------------------------- #

# Provenance for the rows below. Until a row is confirmed against the device
# lab it carries these defaults — i.e. it is a PLACEHOLDER seeded from general
# knowledge, NOT a verified lab result. When the QA lab confirms a device/OS,
# add "source", "owner" and "verified" (ISO date) to that row, e.g.:
#   {"name": "Apple TV 4K (3rd gen)", "video_codecs": [...], "containers": [...],
#    "source": "QA device lab", "owner": "device-test team",
#    "verified": "2026-11-20", "notes": "..."}
# A row with a "verified" date is reported as lab-verified; everything else is
# labelled as an unverified placeholder so no verdict is mistaken for a fact.
_UNVERIFIED_SOURCE = "seeded from general knowledge — NOT lab-verified"
_UNVERIFIED_OWNER = "unassigned"

# Edit these tables when device support changes. Codec names match ffprobe
# codec_name values (h264, hevc, vp9, av1, vp8, mpeg4, ...).
DEVICE_TARGETS: list[dict[str, Any]] = [
    # --- Phones / tablets / computers ---
    {"name": "iPhone / iPad (iOS, Safari)", "video_codecs": ["h264", "hevc"],
     "containers": ["mp4", "mov", "m4v"],
     "notes": "H.264 (High ≤ L4.2) or HEVC in MP4/MOV; no VP9/AV1 on most devices."},
    {"name": "Android phone / tablet (modern, Chrome)",
     "video_codecs": ["h264", "hevc", "vp9", "av1", "vp8", "mpeg4"],
     "containers": ["mp4", "webm", "mkv", "3gp"],
     "notes": "Wide support on modern devices; older/low-end may lack HEVC/AV1 HW decode."},
    {"name": "Windows (Edge / Chrome)", "video_codecs": ["h264", "vp9", "av1", "vp8"],
     "containers": ["mp4", "webm", "mkv"],
     "notes": "HEVC needs the paid HEVC Video Extension; H.264/VP9/AV1 generally fine."},
    {"name": "macOS (Safari)", "video_codecs": ["h264", "hevc", "av1"],
     "containers": ["mp4", "mov", "m4v"],
     "notes": "H.264/HEVC native; AV1 on Apple-silicon/recent Safari; Safari has no VP9."},
    # --- Streaming devices (sticks / boxes) ---
    {"name": "Roku", "video_codecs": ["h264", "hevc", "vp9"],
     "containers": ["mp4", "mkv", "mov"],
     "notes": "H.264/HEVC/VP9 depending on model & container; AV1 only on newest models."},
    {"name": "Amazon Fire TV (Fire OS)", "video_codecs": ["h264", "hevc", "vp9"],
     "containers": ["mp4", "mkv", "mov", "webm"],
     "notes": "H.264/HEVC/VP9; AV1 only on Fire TV Stick 4K Max (2nd gen) and newer."},
    {"name": "Apple TV (tvOS)", "video_codecs": ["h264", "hevc"],
     "containers": ["mp4", "mov", "m4v"],
     "notes": "H.264/HEVC in MP4/MOV; AV1 on Apple TV 4K (3rd gen); no VP9."},
    {"name": "Chromecast / Google TV", "video_codecs": ["h264", "hevc", "vp9"],
     "containers": ["mp4", "webm", "mkv"],
     "notes": "H.264/HEVC/VP9; AV1 on Google TV Streamer (2024) and newer."},
    # --- Smart TVs ---
    {"name": "Samsung Smart TV (Tizen)", "video_codecs": ["h264", "hevc", "vp9", "av1"],
     "containers": ["mp4", "mkv", "webm", "mov", "avi"],
     "notes": "H.264/HEVC/VP9 broadly; AV1 on 2020+ models."},
    {"name": "LG Smart TV (webOS)", "video_codecs": ["h264", "hevc", "vp9", "av1"],
     "containers": ["mp4", "mkv", "webm", "avi"],
     "notes": "H.264/HEVC/VP9 broadly; AV1 on 2020+ (webOS 5.0+) models."},
    {"name": "Vizio SmartCast TV", "video_codecs": ["h264", "hevc", "vp9"],
     "containers": ["mp4", "mkv"],
     "notes": "H.264/HEVC/VP9; AV1 on newer 4K/OLED models only."},
    # --- Game consoles ---
    {"name": "Xbox (Series X|S / One)", "video_codecs": ["h264", "hevc", "vp9", "av1"],
     "containers": ["mp4", "mkv", "mov", "webm"],
     "notes": "H.264/HEVC/VP9 via Media Player app; AV1 on Series X|S."},
    {"name": "PlayStation (PS5 / PS4)", "video_codecs": ["h264", "hevc"],
     "containers": ["mp4", "mkv"],
     "notes": "H.264/HEVC via the Media Player app; no VP9/AV1."},
    # --- Lowest common denominator ---
    {"name": "Universal web <video>", "video_codecs": ["h264"], "containers": ["mp4"],
     "notes": "H.264 + AAC in MP4 is the universal lowest-common-denominator."},
]


def check_devices(meta: dict) -> list[dict]:
    v = meta.get("video") or {}
    codec = v.get("codec")
    containers = _container_aliases(meta.get("container"))

    results = []
    for d in DEVICE_TARGETS:
        codec_ok = (codec in d["video_codecs"]) if codec else None
        cont_ok = bool(containers & set(d["containers"])) if containers else None

        if codec_ok is None or cont_ok is None:
            verdict, reason = "unknown", "could not read codec/container"
        elif codec_ok and cont_ok:
            verdict, reason = "supported", "codec & container supported"
        elif codec_ok and not cont_ok:
            verdict = "likely"
            reason = f"codec OK, but {meta.get('container')} container may need remuxing to MP4"
        else:
            verdict = "unsupported"
            reason = f"codec '{codec}' is not supported"

        verified = d.get("verified")  # ISO date string, present only on lab-confirmed rows
        results.append({
            "device": d["name"],
            "verdict": verdict,
            "reason": reason,
            "notes": d["notes"],
            # Provenance — so every verdict is defensible, not an anonymous guess.
            "source": d.get("source", _UNVERIFIED_SOURCE),
            "owner": d.get("owner", _UNVERIFIED_OWNER),
            "verified": verified,
            "lab_verified": bool(verified),
        })
    return results


# --------------------------------------------------------------------------- #
#  Top-level entry point
# --------------------------------------------------------------------------- #


def analyze_media(path: str) -> dict:
    """Probe a local media file and return technical metadata + compatibility.

    Never raises — returns {"available": False, "note": ...} on any problem so a
    missing ffprobe or an odd file cannot break the request.
    """
    ffprobe = ffprobe_path()
    if not ffprobe:
        return {
            "available": False,
            "note": "ffprobe not found — install ffmpeg (see DEPLOYMENT.md) or set "
                    "FFPROBE_PATH to enable platform & device compatibility checks.",
        }
    probe = _run_ffprobe(path, ffprobe)
    if not probe:
        return {
            "available": False,
            "note": "ffprobe could not read this file (unsupported or corrupt container).",
        }
    try:
        meta = extract_metadata(probe)
        return {
            "available": True,
            "metadata": meta,
            "platform_readiness": check_platforms(meta),
            "device_compatibility": check_devices(meta),
        }
    except Exception as e:  # noqa: BLE001 — never break the request over metadata
        return {"available": False, "note": f"Could not interpret ffprobe output: {e}"}
