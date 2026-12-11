# 🗺️ VidVerify — Roadmap

**Last updated:** 2026-12-11

This roadmap tracks what's implemented and the plan for new validation features.
See [FEATURES.md](FEATURES.md) for full descriptions and examples of each feature.

---

## ✅ Phase 1 — Implemented & working (as of 2026-12-11)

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

## 🧭 Planned work

**Architecture note — two engines.** The new features split across two engines
that we keep separate and then merge into one report:

- **AI engine (Gemini):** things it can *see / hear* — scorecard, PII, caption
  accuracy, contrast / missing-captions.
- **Deterministic engine (ffprobe):** file *facts* — platform specs and device
  compatibility.

The clean pattern: run `ffprobe` → feed the facts into the prompt as context (so
Gemini can *explain* them in plain language) → render the deterministic verdicts
directly → the **scorecard aggregates both engines** into one grade.

### Phase 2 — Quick wins (pure prompt / schema / UI, no new dependencies)
- **A. Overall scorecard / grade** — aggregate the existing checks into one
  verdict + 0–100 score + badge. *Lowest effort, highest perceived value; derived
  entirely from data the app already produces.*
- **B. PII / sensitive-info exposure** — new schema block + prompt rule + UI
  table. *Low effort. Reliability caveat: flags for human review; may miss fast or
  blurred items — never treat as exhaustive.*

### Phase 3 — ffprobe deterministic engine
- **Video metadata extraction** — run `ffprobe` on the already-saved temp upload;
  parse container, video codec + profile/level, resolution, fps, bit depth,
  color space, audio codec, channels, bitrate.
- **C. Platform-readiness (social)** — exact aspect / duration / resolution vs.
  Instagram / YouTube / TikTok presets.
- **D. Device playback compatibility** — codec/container vs. per-device support
  tables (Android/iOS, tablets, Roku, Windows/Mac, smart TVs).
- **Notes / dependencies:**
  - New **system dependency**: the `ffmpeg` / `ffprobe` binary (not a pip
    package). Needs a local install and a Render build change (apt package or a
    Docker image).
  - **Graceful fallback**: if `ffprobe` is missing, skip this section with a clear
    note so the rest of the app still works — don't couple the AI features to the
    binary.
  - Keep Gemini **out of the verdict**: facts come from ffprobe, plain-language
    explanation from the model.

### Phase 4 — Polish
- **E. Caption / subtitle accuracy** — compare burned-in OCR captions vs. the
  transcript (wording + sync + missing spans). *Sidecar `.srt` handling optional /
  later.*
- **F. Accessibility audit** — contrast + missing-captions via prompt.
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
