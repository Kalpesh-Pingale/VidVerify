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
  `no_abusive_language`, `brand_safe`.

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
A **deterministic** 0–100 score and a verdict (Pass / Pass with warnings / Needs
review / Fail) shown at the top of each report, derived from the structured
results — content flags, abusive language, PII, audio↔video mismatches and
technical issues — so it is reproducible and fully explainable (no AI guesswork).
> **Example:** Good quality but one profanity hit and a late logo → **82/100,
> "Pass with warnings,"** listing each deduction with its timestamp, behind a
> green/amber/red badge so the go/no-go is obvious at a glance.

### 10. PII / sensitive-info exposure
Scans the frames (on-screen text, visible documents, shown screens) and the
speech for personal/sensitive data a publisher would normally redact.
> **Example:** A car vlog. At `00:14` the dashcam catches another car's plate;
> at `00:32` a laptop screen shows a Gmail inbox; at `01:05` a phone number is
> read aloud. → Each is flagged with timestamp, type (plate / email / phone /
> face / document / credential / private screen), the readable value (highly
> sensitive values partly masked), severity, and a redaction recommendation.
> Mirrored by the `no_pii_exposure` QA check.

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

### A. Platform-readiness check (social platforms)
Validates the video's specs against a chosen platform preset.
> **Example:** A 1920×1080 (16:9), 3-minute clip against **Instagram Reels** →
> FAIL aspect ratio (wants 9:16 vertical), FAIL duration (max 90s), PASS
> resolution. Against **YouTube** → all PASS.

### B. Device playback compatibility (via `ffprobe` — deterministic, no AI guessing)
Reads the real container / codec / encoding metadata with **ffprobe** and
compares it against per-device support tables (Android & iOS phones, tablets,
Roku, Windows & Mac laptops, smart TVs).
> **Example:** An **HEVC-in-MKV** file → FAIL on iOS Safari (needs H.264 High
> ≤ L4.2, or HEVC in MP4/MOV), container-dependent on Roku, narrower support on
> older Android. ffprobe reports the hard facts (codec, profile/level,
> resolution, fps, bit depth, audio codec, bitrate); Gemini only *explains* them
> in plain language.
>
> ⚠️ This is **not** an AI feature — Gemini cannot read codecs and would
> hallucinate a guess. The compatibility verdict is pure metadata + rules.

### C. Caption / subtitle accuracy
Compares on-screen (burned-in) captions to what's actually spoken.
> **Example:** Subtitle reads "Let's get started" @ `00:03` but the speaker says
> "Let's get it started" → mismatch. Speaker talks `00:10–00:20` with no captions
> → "missing captions." Captions lag the audio ~1s → sync issue.

### D. Accessibility audit
Checks accessibility signals and harm risks.
> **Example:** Light-grey text on white @ `00:08` → "low contrast, hard to read."
> No captions anywhere → "spoken content has no captions."
>
> ⚠️ **Flashing/strobe (photosensitive-epilepsy) detection is a known
> limitation:** Gemini samples ~1 frame/sec, too coarse to measure flash rate
> reliably. If added, it must use real frame decoding (ffmpeg/OpenCV), not the
> model — otherwise it will hallucinate.
