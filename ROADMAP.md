# 🗺️ VidVerify — Roadmap

**Last updated:** 2026-12-11

This roadmap tracks what's implemented and the plan for new validation features.
See [FEATURES.md](FEATURES.md) for full descriptions and examples of each feature.

---

## ✅ Phase 1 — Implemented (2026-12-06)

- Full timestamp-anchored analysis: scenes, objects, OCR, people, logos/brands,
  speech transcript, non-speech audio, key moments, timeline, sentiment-over-time.
- Video categorization (primary category, tags, maturity rating, sensitive content).
- Audio ↔ video relevance check (flags mismatched / overdubbed audio).
- **Abusive / offensive language detection** (speech + on-screen text; new
  `no_abusive_language` check).
- QA / validation pass: technical quality, content flags, and 11 pass/fail checks.
- Interactive Q&A across one or more videos (free-form comparison).
- Custom instructions (free-form) → `custom_findings`.
- Model picker + PDF export.
- Hardened prompt + self-heal JSON parsing + 429-vs-overload handling.

---

## ✅ Phase 2 — Scorecard + PII  (implemented 2026-12-11)

- **Overall scorecard / grade** — a **deterministic** 0–100 score + verdict
  (Pass / Pass with warnings / Needs review / Fail) at the top of each report,
  computed in the frontend from content flags, abusive language, PII,
  audio↔video mismatches and technical issues. Reproducible and fully
  explainable; duplicate signals are de-duplicated — both abusive-language
  content flags and the same profanity mirrored in speech + subtitle — so
  nothing is counted twice.
- **PII / sensitive-info exposure** — new `pii_exposure` schema block + analysis
  instruction + `no_pii_exposure` QA check, rendered as a table with a header
  warning chip. *Reliability caveat: flags for human review; may miss fast or
  blurred items — not exhaustive.*

## ✅ Phase 3 — ffprobe deterministic engine  (implemented 2026-12-14)

Code landed in [`backend/mediaprobe.py`](backend/mediaprobe.py) (wired into
`main.py`, rendered in `static/index.html`). Logic is unit-tested against mock
ffprobe output; **live verification needs `ffprobe` installed** (see
[DEPLOYMENT.md](DEPLOYMENT.md)).

- **Video metadata extraction** — runs `ffprobe` on the already-saved temp upload
  and parses container, video codec + profile/level, resolution, fps, bit depth,
  pixel format, audio codec, channels, sample rate, bitrate, duration, size.
- **Platform-readiness (social)** — aspect / duration / resolution / codec /
  container vs. presets for Instagram Reels & Feed, TikTok, YouTube, YouTube
  Shorts, X. Pass / warn / fail with the failing criteria listed.
- **Device playback compatibility** — codec + container vs. per-target tables for
  common US targets (iPhone/iPad, Android, Windows, macOS, Roku, Amazon Fire TV,
  Apple TV, Chromecast/Google TV, Samsung/LG/Vizio smart TVs, Xbox, PlayStation,
  universal web `<video>`) → supported / likely (needs remux) / unsupported, with
  reason + notes.
- **Graceful fallback** — if `ffprobe` is absent the section is skipped with a
  note; the rest of the app is unaffected. Binary is resolved via `FFPROBE_PATH`,
  then `PATH`, then the optional `static-ffmpeg` pip package.
- Deterministic throughout — **Gemini is not involved** in these verdicts.

## ✅ Fast Q&A — text-first  (implemented 2026-12-16, supersedes caching)

Follow-up Q&A no longer re-sends the video at all. `/api/ask` now answers from each
video's **stored analysis JSON** via `ask_text(...)` ([`backend/analyzer.py`](backend/analyzer.py))
and the `QA_TEXT` prompt ([`Prompt.md`](Prompt.md)) — the heavy video tokens are
never re-ingested, so Q&A is fast and cheap, and it works even after the Gemini
file is purged/expired. Trade-off: answers are limited to what the analysis
captured (the prompt says so and declines to guess).

*Why the pivot:* the earlier **Q&A context caching** (`CachedContent`,
implemented 2026-12-15) turned out to 404 on `gemini-3.8-flash` (`caches.create`
not supported), so it fell back to re-sending the whole video **inline every
question** — which, with model overload (503) retries, made Q&A take minutes. The
video-grounded `ask` + caching path is retained for a possible future "re-examine
video" toggle (hybrid Q&A), and the backend now remembers a model that 404s and
stops retrying caching for it (`_cache_unsupported`).

> Also landed 2026-12-15: on-demand data purge — `DELETE /api/videos/{id}` and
> `DELETE /api/videos` remove the uploaded copy from Gemini's Files API (which
> otherwise auto-expires in ~48h); and device-compatibility verdicts now carry
> provenance (`source` / `owner` / `verified` / `lab_verified`) so each row can
> be marked lab-verified instead of a general-knowledge placeholder.

## 🧭 Planned work

### Phase 4 — Polish
- ✅ **A. Caption / subtitle accuracy** *(implemented 2026-12-15)* — new
  `caption_subtitle_accuracy` schema block + analysis instruction + `captions_accurate`
  QA check. The model compares burned-in captions/subtitles against the spoken
  transcript and flags wording mismatches, missing/extra captions, out-of-sync
  spans, misspellings and untranslated spans (with a `spoken` vs `caption` pair,
  severity and timestamp). Rendered as its own report section + a "💬 caption
  issues" header chip, and folded into the deterministic scorecard with lighter
  weights (high −6 / medium −3 / low −1, de-duplicated) since it's a quality/
  accessibility signal, not content severity. Only assessed when captions are
  actually present. *Sidecar `.srt` handling still optional / later.*
- ✅ **B. Accessibility audit** *(implemented 2026-12-15)* — new `accessibility`
  schema block + analysis instruction + `no_accessibility_issues` QA check. The
  model flags low-contrast/unreadable text, text over busy backgrounds, speech
  without captions, and audio-only or colour-only information (each with type,
  severity, timestamp and a recommendation), plus overall captioning coverage and
  an accessibility rating. Rendered as its own section + a "♿ accessibility
  issues" header chip, folded into the scorecard with the same lighter weights as
  captions (high −6 / medium −3 / low −1, de-duplicated). **Strobe/flash
  detection stays deferred** — the UI shows a static caveat that photosensitivity
  risk is *not* evaluated (frame sampling is too coarse; it needs ffmpeg/OpenCV,
  not the model). Contrast is judged qualitatively, never as invented ratios.

### Phase 5 — Richer device verdict *(optional; low effort, high value)*
Fold metadata **already extracted** by `extract_metadata()` but not yet used by
`check_devices()` into the per-device verdict, so "supported" stops meaning
"codec+container only":
- **Codec profile + level** (e.g. H.264 High L5.2, 4K60) vs per-device ceilings.
- **Bit depth / HDR** (`pix_fmt` 10-bit, HDR10/Dolby Vision) — plays on newer
  targets, not older ones.
- **Audio codec** — the tables say "codec & container" but only *video* codec is
  checked; AC-3 / E-AC-3 / DTS can leave web `<video>` and many phones silent.

### Phase 6 — Deterministic ffprobe validation suite *(driven by team requirements)*
Further **header-level, no-AI, no-frame-decode** checks ffprobe already supports
but VidVerify does not yet validate. Scope to what the device-testing team
actually asks for:
1. **Integrity / corruption** — truncated or malformed files, decode-error counts
   (`-count_frames`), flagged before analysis.
2. **Audio presence & A/V sync offset** — missing audio stream, or `start_time`
   skew between audio and video.
3. **Variable vs constant frame rate** — `avg_frame_rate` vs `r_frame_rate`
   mismatch (VFR sync issues on some players/editors).
4. **Extra streams** — embedded subtitle tracks, multiple audio languages,
   attached cover art, timecode/data streams.
5. **Rotation metadata** — `rotate` tag / display matrix (portrait-as-landscape
   renders sideways on players that ignore the flag).
6. **Bitrate sanity** — suspiciously low bitrate for the resolution (re-compressed
   / poor quality) or excessively high (upload-size problems).
7. **Metadata / privacy leakage** — `format.tags`: GPS location, device
   make/model, authoring software, author. *Deterministic — complements the
   Phase 2 (AI-based) PII feature.*
8. **Faststart / `moov` atom placement** — is the MP4 progressively streamable
   (moov at front) or does it need a full download first.
9. **Keyframe interval (GOP)** — relevant to HLS / streaming readiness.

*Out of scope for ffprobe (deferred — needs frame decoding or the model): strobe/
flash timing, visual quality, caption accuracy, scene content.*

---

## ⚠️ Risks & considerations

- **Prompt bloat / truncation / cost.** Each new AI dimension enlarges the single
  JSON object → more truncation risk under load, slower responses, higher cost,
  and more chance a lighter model leaves keys half-filled. Mitigate with
  **per-check toggles** (let the user choose which checks to run) and/or
  `GEMINI_MAX_OUTPUT_TOKENS`.
- **System dependency** for ffprobe on the deploy host (Render).
- **Strobe detection** is fundamentally unreliable via ~1 fps frame sampling —
  don't ship it on the model.
- **Device support tables go stale** as OS/device versions change and
  hardware-decode varies by chipset — label results "likely compatible" and
  refresh periodically.
- **Phase it, don't big-bang.** Ship and measure each phase (especially its
  token/cost impact) before starting the next.

---

## ❓ Does a paid / billing-enabled Gemini API key fix the Gemini limitations?

**Partly — it fixes the *operational* problems, not the *fundamental* ones.**

A licensed key (billing enabled) **helps**:
- Much higher **rate limits** → far fewer `429` quota errors (video analysis is
  token-heavy, so free-tier limits are easy to hit).
- Ability to raise `max_output_tokens` → fewer **truncated JSON** replies.
- Higher throughput and access to larger / more capable models → better accuracy
  and fewer self-heal retries. (Transient `503` overload can still happen, but
  less often.)

A paid key **does not fix** these, because they aren't about quota:
- Gemini still **can't read codecs/containers**, so device compatibility still
  requires **ffprobe**.
- Frame sampling (~1 fps) is unchanged, so **strobe/flash timing** still can't be
  measured by the model.
- **Hallucination** is reduced by prompt design, grounding, and deterministic
  facts (ffprobe) — not by paying for the key.

**Bottom line:** a paid key is worth it for reliability and scale, but the ffprobe
engine is still required regardless of key tier.
