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

## 🧭 Planned work

### Phase 4 — Polish
- **A. Caption / subtitle accuracy** — compare burned-in OCR captions vs. the
  transcript (wording + sync + missing spans). *Sidecar `.srt` handling optional /
  later.*
- **B. Accessibility audit** — contrast + missing-captions via prompt.
  **Strobe/flash detection is deferred** — it needs real frame decoding
  (ffmpeg/OpenCV), not the model, or it will hallucinate.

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
