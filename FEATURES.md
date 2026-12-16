# 🎬 VidVerify — Features

VidVerify is an AI **video analysis & validation** tool. Upload one or more
videos and get a timestamp-anchored report (powered by Google Gemini's native
video + audio understanding), then ask free-form follow-up questions.

This file describes **what the app does today** and, separately, the **features
that are planned**. Planned features are clearly marked and are **not yet
implemented** — see [ROADMAP.md](ROADMAP.md) for sequencing, effort and risks.

---

## ✅ Current features (implemented)

### 1. Full video analysis
Every video is broken into timestamp-anchored sections; every timestamp is
clickable and seeks the in-browser player:
- **Scenes & scene changes** — time span, title, description, setting,
  transition type (`cut`/`fade`/`dissolve`/`wipe`), sentiment.
- **Objects** — notable items and when they appear.
- **On-screen text (OCR)** — titles, captions, signs, lower-thirds, watermarks,
  quoted verbatim with type and location.
- **People** — Person 1 / Person 2 / …, description, actions, when they appear
  (public figures named only when highly confident).
- **Logos & brands** — with timestamps and confidence.
- **Speech & audio** — timestamped transcript with speaker turns, plus
  non-speech audio (music, SFX, silence, applause, laughter) and whether
  background music is present.
- **Key moments, timeline, and sentiment-over-time.**

### 2. Video categorization
Classifies each video with a single best-fit **primary category** (Sports, News,
Advertisement, Film/TV, Music video, Gaming, Documentary, Tutorial, Vlog, …),
extra **tags**, a **maturity rating** (G/PG/PG-13/R/…), and which
**sensitive-content** types are present.

### 3. Audio ↔ video relevance check
Judges whether the audio actually fits the visuals and flags mismatches with
timestamps.
> **Example:** A football match should have live crowd noise + commentary. If the
> audio is scripted movie dialogue instead, it's flagged as a mismatch (possible
> overdub, wrong soundtrack, or misleading edit).

### 4. Abusive / offensive language detection
Scans **both the spoken audio and the on-screen text** for profanity, slurs, hate
speech, sexual/harassing language, threats and insults.
> **Example:** At `00:45` a speaker uses a slur → flagged with the verbatim quote,
> source (speech vs. on-screen text), category (slur), who it's directed at,
> severity (high), and language. Kept consistent with the content flags and the
> `no_abusive_language` QA check.

### 5. QA / validation pass
- **Technical quality** — resolution guess, aspect ratio, and issues such as
  black/blank frames, freeze frames, blur, shake, silence, audio clipping and
  sync problems (each with a timestamp).
- **Content flags** — potentially sensitive content (violence, weapons, nudity,
  substances, hate symbols, graphic, unsafe acts) with severity.
- **Pass / fail checks** — `has_audio`, `has_speech`, `has_music`,
  `readable_onscreen_text`, `no_black_or_blank_frames`, `no_freeze_frames`,
  `audio_video_in_sync`, `audio_matches_video`, `no_obvious_quality_issues`,
  `no_abusive_language`, `no_pii_exposure`, `captions_accurate`, `brand_safe`.

### 6. Interactive Q&A
Ask free-form questions about one or more already-analyzed videos (no re-upload).
Selecting multiple videos lets you **compare them in free-form text**.

### 7. Custom instructions
Supply your own instructions/questions at analysis time (e.g. an ad brief or
brand rules); answers come back in a `custom_findings` section.
> *Today this is free-form. A structured, requirement-by-requirement pass/fail
> version is planned — see ROADMAP.*

### 8. Model picker + PDF export
Choose the Gemini model per request from a dropdown (switch if one is
overloaded), and download a clean, print-friendly PDF of the results.

### 9. Overall scorecard / grade
A **deterministic** 0–100 score and a verdict shown at the top of each report,
derived entirely from the structured results — so it is reproducible and fully
explainable (no AI guesswork). It is computed in the browser and never calls the
model.

**How the score is calculated.** Every report starts at **100**. Points are
deducted for each issue found, weighted by severity, and the total is clamped to
the 0–100 range:

| Signal | high | medium | low |
|---|---|---|---|
| Content flags (violence, weapons, nudity, …) | −15 | −8 | −3 |
| Abusive / offensive language | −15 | −8 | −3 |
| PII / sensitive-info exposure | −15 | −8 | −3 |
| Audio ↔ video mismatch | −10 | −5 | −2 |
| Technical-quality issue (freeze, black frame, blur, …) | −5 | −5 | −5 |
| Caption / subtitle issue (accessibility/quality) | −6 | −3 | −1 |

An extra **−10** applies when `audio_video_alignment.match` is `mismatch`.

**Verdict bands:** ≥ 90 **Pass** · 70–89 **Pass with warnings** · 50–69 **Needs
review** · < 50 **Fail**.

**De-duplication.** The same item logged twice is penalised only once — e.g. a
profanity captured in both the spoken audio and the burned-in subtitle, or an
abusive-language item that is also mirrored into `content_flags`.

**Floor at 0.** Deductions can exceed 100; the score never drops below 0, so any
catastrophic video reads as `0 / 100 — Fail`.

> **Worked example — a clean-ish film clip ("Fury"): 89 / 100.**
> One medium audio↔video mismatch (a modern music remix laid over the WWII scene,
> −5) + two low-severity profanities ("goddamn", "bullshit", −3 each) = **−11** →
> **89, "Pass with warnings."** Each profanity appears in both speech and
> subtitle, but de-dup counts it once.
>
> **Worked example — a violent heist scene ("American Heist"): 0 / 100.**
> weapons (high, −15) + execution violence (high, −15) + three high-severity
> abusive lines (−15 each = −45) + property destruction (medium, −8) + seven more
> medium profanities (−8 each = −56) + a visible licence plate (low PII, −3)
> = **−142**, clamped to **0, "Fail."**

### 10. PII / sensitive-info exposure
Scans the frames (on-screen text, visible documents, shown screens) and the
speech for personal/sensitive data a publisher would normally redact.
> **Example:** A car vlog. At `00:14` the dashcam catches another car's plate;
> at `00:32` a laptop screen shows a Gmail inbox; at `01:05` a phone number is
> read aloud. → Each is flagged with timestamp, type (plate / email / phone /
> face / document / credential / private screen), the readable value (highly
> sensitive values partly masked), severity, and a redaction recommendation.
> Mirrored by the `no_pii_exposure` QA check.

### 11. Platform-readiness check (social platforms)
**Deterministic** (ffprobe, no AI): validates the file's real specs — aspect
ratio, duration, resolution, video codec and container — against presets for
**Instagram Reels / Feed, TikTok, YouTube, YouTube Shorts and X**, with a
pass / warn / fail verdict and the failing criteria spelled out.
> **Example:** A 1920×1080 (16:9) clip against **Instagram Reels** → FAIL aspect
> ratio (wants 9:16); against **YouTube** → PASS. A vertical 1080×1920 H.264 MP4
> passes Reels, TikTok and Shorts but fails Feed (wrong aspect) and X.
>
> Requires `ffprobe` (ffmpeg) — see [DEPLOYMENT.md](DEPLOYMENT.md). Without it the
> section is skipped gracefully.

### 12. Device playback compatibility (via `ffprobe`)
**Deterministic** (ffprobe, no AI): compares the file's container + codec against
per-target support tables for the common US playback targets — **iPhone/iPad,
Android, Windows, macOS, Roku, Amazon Fire TV, Apple TV, Chromecast/Google TV,
Samsung (Tizen), LG (webOS) & Vizio smart TVs, Xbox, PlayStation, and universal
web `<video>`** — returning supported / likely (needs remux) / unsupported with
the reason and a notes column.
> **Example:** An **HEVC-in-MKV** file → `likely` on iOS & macOS (HEVC OK, but the
> MKV container needs remuxing to MP4), `unsupported` on Windows (HEVC needs the
> paid extension) and universal web (`h264`/MP4 only), `supported` on Android and
> Roku. A plain H.264 MP4 is `supported` everywhere.

### 13. Caption / subtitle accuracy
Compares **burned-in captions/subtitles** against the spoken transcript and flags
wording **mismatches**, **missing**/**extra** captions, **out-of-sync** spans,
**misspellings** and **untranslated** spans — each with a `spoken` vs `caption`
pair, severity and timestamp — plus `captions_present`, `coverage` and
`overall_accuracy`. Only assessed when captions are actually present; a video with
none is never penalised. Shown as its own section + a "💬 caption issues" header
chip, mirrored by the `captions_accurate` QA check, and folded into the scorecard
with lighter weights (high −6 / medium −3 / low −1).
> **Example:** Subtitle reads "Let's get started" @ `00:03` but the speaker says
> "Let's get it started" → `mismatch`. Speaker talks `00:10–00:20` with no caption
> → `missing_caption`. Captions lag the audio ~1s → `out_of_sync`.

### 14. Accessibility audit
Flags accessibility barriers for viewers with visual, hearing or cognitive needs:
**low-contrast** or unreadable on-screen text, text that is **too small/brief** or
over a **busy background**, spoken content with **no captions**, important
**audio-only** information, and **colour-only** information — each with a type,
severity, timestamp and a concrete recommendation, plus overall captioning
coverage and an accessibility rating. Shown as its own section + a "♿
accessibility issues" header chip, mirrored by the `no_accessibility_issues` QA
check, and folded into the scorecard with lighter weights (high −6 / medium −3 /
low −1). Contrast is judged qualitatively, never as invented ratios.
> **Example:** Light-grey text on a white background @ `00:08` → `low_contrast_text`
> (recommend higher contrast). A phone number given only in speech with no on-screen
> text → `audio_only_information`.
>
> ⚠️ **Flashing / strobe (photosensitive-seizure) risk is deliberately NOT
> evaluated** — Gemini samples ~1 frame/sec, too coarse to measure flash rate; the
> report shows a caveat pointing to a dedicated tool (e.g. PEAT). Adding it would
> require real frame decoding (ffmpeg/OpenCV), not the model.

### Reliability & safety design
Hardened prompt (**RICE POT**) with anti-hallucination rules ("observe, never
invent"), robust JSON parsing with **self-heal** retries on malformed output, a
clear distinction between **rate-limit/quota (429)** and genuine **overload**,
and relaxed safety filters so sensitive content is *described and flagged* rather
than refused.

---

## 🧭 Planned features (NOT yet implemented)

These are proposed and **not built yet**. See [ROADMAP.md](ROADMAP.md) for
phasing, effort and risks.

### Richer device verdict & deterministic ffprobe suite (Phases 5–6)
Fold codec profile/level, bit depth/HDR and audio codec into the device verdict,
and add further header-level ffprobe checks (integrity, A/V sync, VFR, rotation,
metadata/GPS leakage, faststart, …). Scoped to the device-testing team's needs —
see [ROADMAP.md](ROADMAP.md) Phases 5 and 6 for the full list.

> **Flashing / strobe (photosensitive-seizure) detection remains deferred** — it
> needs real frame decoding (ffmpeg/OpenCV), not the model, or it will
> hallucinate; the accessibility audit (#14) shows a caveat that it is not checked.
