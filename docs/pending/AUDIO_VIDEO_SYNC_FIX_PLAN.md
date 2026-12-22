# Studio-Grade Educational Video Generation & Audio–Video Sync Plan (End-to-End)

**Status:** Master Blueprint — Ready for Implementation  
**Scope:** `Connectors/jinvexa/video_generator.py`, `Connectors/jinvexa/tts.py`, `Connectors/Dockerfile`, `Agents/jinvexa/TeachingAgent.py`, and `Connectors/tests/test_video_generator.py`  
**Goal:** Produce **100% synchronized, studio-grade, eye-pleasing white/light-theme animated learning videos** (`1280×720`, `24 FPS`, H.264 + mastered AAC + real-time captions) with zero A/V drift, real content-driven visuals, crisp typography, smooth transitions, and isolated worker reliability.

---

## 1. Root Cause Analysis (Current Gaps)

| # | Gap / Root Cause | Current Behavior | Impact |
|---|---|---|---|
| 1 | **Proportional word-count timing** | Single monolithic `audio.mp3`; video splits duration by `len(scene.narration.split()) / total_words`. | Scenes drift away from speech; cumulative lag grows every chapter. |
| 2 | **Discarded TTS timestamps** | `edge-tts` emits exact `WordBoundary` events, but only raw MP3 bytes are kept. | Captions jump early/late instead of locking to spoken words. |
| 3 | **Two diverging scripts** | Cards/captions read `lesson_text` Markdown; TTS reads a separate/cleaned narration. | Burned-in text doesn't match what the narrator says. |
| 4 | **Silence-padding stretch bug** | `140.9s` speech padded to `150.0s`, while video stretches to `180.0s` (`1.28×`). | Guaranteed progressive desync + ~`39s` dead silent tail. |
| 5 | **Keyword-guessed visuals & placeholder data** | `plan_scenes()` picks templates via simple keywords; `chart` uses hardcoded `38/56/52/78/94%`. | Visuals don't always reflect real numbers, architecture names, or code snippets. |
| 6 | **Hardcoded card spotlight & fake waveform** | Spotlight advances by `int(progress * 3)`; waveform uses `math.sin()`. | Card highlights miss spoken cues; waveform moves even during pauses. |
| 7 | **No audio mastering or micro-fades** | Raw TTS spliced without loudness normalization or edge fades. | Volume differs between voices/chapters; audible clicks at cuts. |
| 8 | **In-process CPU contention** | `ffmpeg` runs inside `connectors`, pegging CPU (`177%`) and timing out `edge-tts`. | Planned `audio` lessons degrade to `text` during concurrent video renders. |
| 9 | **Missing brand fonts & code template** | Linux falls back to `DejaVuSans`; no light-theme syntax-highlighted code view. | Typography looks heavier/wider than the Jinvexa UI; code concepts lack visual walkthroughs. |

---

## 2. Target Architecture — Scene-Locked Studio Pipeline

```mermaid
flowchart LR
    A["Lesson Content\n(Markdown)"] --> B["Structured Storyboard\n(LLM JSON + Validator)"]
    B --> C["Per-Scene TTS\n(Andrew/Ava + WordBoundary)"]
    C --> D["Audio Mastering\n(LUFS -16, 20ms fades, chime)"]
    D --> E["Exact Timeline Builder\n(ffprobe per scene MP3)"]
    E --> F["Visual Renderer\n(Inter + 7 Light Templates + Transitions)"]
    E --> G["Synced Captions\n(Exact SRT / WebVTT / Subtitle Pill)"]
    F --> H["FFmpeg Final Mux\n(CFR 24fps, faststart, poster.png)"]
    D --> H
    G --> H
    H --> I["Automated QA Gate\n(A/V parity, silence, clipping)"]
```

### Non-Negotiable Core Rule
> **Audio duration drives video duration — never the reverse.**  
> One single `PlannedScene` storyboard drives **TTS narration, exact scene bounds, visual data/code, highlight cues, and captions**.

---

## 3. Data Contract (Single Source of Truth)

```python
@dataclass(frozen=True)
class WordCue:
    text: str
    start_s: float   # offset relative to scene MP3 start
    end_s: float

@dataclass(frozen=True)
class BulletItem:
    label: str       # short card header (e.g. "Step 1: Auth")
    text: str        # concise on-screen body (<= 16 words)
    spoken_anchor: str  # exact phrase in spoken_text that triggers highlight

@dataclass(frozen=True)
class ChartBar:
    label: str
    value: float
    unit: str = "%"

@dataclass(frozen=True)
class PlannedScene:
    scene_id: str
    title: str
    visual_type: str  # "title" | "flow" | "network" | "compare" | "chart" | "code" | "concept" | "recap"
    spoken_text: str  # exact markdown-stripped script sent to TTS
    bullets: list[BulletItem]
    chart_bars: list[ChartBar] = field(default_factory=list)   # real numbers only (never fake!)
    code_snippet: str = ""                                     # used by "code" template
    code_language: str = "python"
    highlight_lines: list[list[int]] = field(default_factory=list)

@dataclass(frozen=True)
class TimedScene:
    scene: PlannedScene
    audio_path: Path
    lead_in_s: float            # 0.45s clean title entrance before voice starts
    speech_duration_s: float    # exact ffprobe duration of scene MP3
    settle_s: float             # 0.75s calm absorption pause before transition
    global_start_s: float
    global_end_s: float
    word_cues: list[WordCue]    # shifted to global_start_s + lead_in_s
    bullet_start_s: list[float] # exact timestamp each card/step/bar/line activates
    rms_envelope: list[float]   # real audio energy per 0.1s slice for authentic waveform
```

---

## 4. End-to-End Implementation Phases

### Phase 1 — Structured Storyboard & 7 Learning Templates
1. **LLM Storyboard Generator (with deterministic fallback):**
   - Generate clean JSON storyboard directly from the lesson markdown:
     - `title` (concise hook), `flow` (exact step labels), `network` (real layer/service names), `compare` (real A vs B names + concise points), `chart` (**real numeric comparisons from the lesson** — fall back to `concept` if no real data exists!), `code` (short runnable snippet ≤ 10 lines + spoken line highlights), `concept` (3 crisp takeaways), and `recap` (final summary).
   - Strict validator: enforce max card word counts so text **never overflows or clips**.
2. **Add Missing Templates:**
   - **`title` (Opening Hook, 4–6s):** Course badge, bold lesson title, instructor voice chip (*Andrew* / *Ava*), subtle animated dot-grid drift, and exact lesson duration.
   - **`code` (Light-Theme IDE Walkthrough):** Clean `#F8FAFC` editor card, macOS window dots, filename tab, subtle line numbers, **syntax highlighting** (Cobalt keywords, Teal strings, Slate comments, Indigo types), and **animated cobalt line-highlight bar** moving to each line as the narrator explains it!
   - **`recap` (Closing Summary):** Clean numbered checklist of the lesson's 3–4 core takeaways with animated checkmarks popping in.
3. **Typography & Design System Parity (`Connectors/Dockerfile`):**
   - Bundle **`Inter`** (`Regular`, `Medium`, `SemiBold`, `Bold`) and **`JetBrains Mono`** directly into `/usr/share/fonts/` inside the Docker image so Linux rendering matches the Jinvexa web app pixel-for-pixel.
   - Keep the **100% pure white / light editorial palette** (`#FFFFFF` → `#F4F7FC`, separate tinted blue/mint ambient glow layers with zero dark blur halo, cached soft Gaussian drop shadows).

---

### Phase 2 — Real TTS Timestamps & Broadcast Audio Mastering (`tts.py`)
1. **Add `synthesize_with_timings(text: str, voice: str)`:**
   - Stream `edge_tts.Communicate(text, voice)` events and capture:
     - Audio chunks (`event["type"] == "audio"`)
     - Millisecond word timings (`event["type"] == "WordBoundary"`, dividing `offset` & `duration` by `10_000_000.0`).
   - Fallback when `WordBoundary` is absent: proportional sentence timing strictly **inside that single scene** (drift bounded to `<0.3s`).
2. **Single sanitizer:** Reuse `markdown_to_speech()` everywhere so TTS never pronounces `#`, `**`, backticks, or table pipes.
3. **Broadcast-grade audio polish (FFmpeg filter chain):**
   - Normalize loudness to **`-16 LUFS`** (`loudnorm=I=-16:TP=-1.5:LRA=11`) so **Andrew** and **Ava** sound warm, clear, and consistent across all lessons.
   - Apply **`20ms` micro fade-in / fade-out** on every scene MP3 to prevent clicks/pops at scene boundaries.
   - Extract real **`rms_envelope`** (per `0.1s` frame) from the mastered audio so the header speaking waveform moves strictly with the narrator's real voice and goes calm during pauses!
   - Add an optional **soft transition chime (`-26 dB`)** on the opening title and closing recap (pure synthesized harmonic tone, zero licensing issues).

---

### Phase 3 — Exact Audio-Driven Timeline & Zero Silent Stretch (`video_generator.py`)
1. For every scene:
   - Synthesize & master `scene_{i:02d}.mp3` + `word_cues`.
   - Measure exact `speech_duration_s = probe_audio_duration(scene_mp3)`.
   - Set `lead_in_s = 0.45`, `settle_s = 0.75`, `scene_total_s = lead_in_s + speech_duration_s + settle_s`.
2. Build `scene_{i:02d}_timed.mp3` with exact silence padding:
   ```bash
   ffmpeg -y -i scene_00.mp3 \
     -af "adelay=450|450,apad=pad_dur=0.75,afade=t=in:st=0:d=0.02" \
     -t <scene_total_s> \
     -ar 24000 -ac 1 -c:a libmp3lame -b:a 96k scene_00_timed.mp3
   ```
3. Concatenate with `-f concat -safe 0 -c copy` (identical codec/sample rate = **zero splice drift**).
4. **Clean `180s` floor handling (no stretching!):**
   - Scenes `0..N-1` are **never** stretched to reach `180s`.
   - If `sum(scene_total_s) < 180.0`, append the **`recap` scene** with a short spoken outro summarizing the 3 key takeaways, and absorb any tiny remaining tail (`≤ 15s`) calmly inside the closing recap card with a gentle fade-out.

---

### Phase 4 — Cue-Locked Motion Graphics, Smooth Transitions & Smart Captions
1. **Anchor-driven visual reveals:**
   - Map each `BulletItem.spoken_anchor` to its exact `WordCue.start_s` inside the scene.
   - `t = 0.00..0.45s`: Title badge, headline, and accent underline animate in *before* the narrator speaks.
   - `t = bullet_start_s[k]`: Card/step/bar/code-line `k` animates in and gains its subtle cobalt/teal highlight ring right as the narrator says it!
   - `t = speech_end..scene_end`: Waveform settles flat; diagram rests calmly before transitioning.
2. **Smooth cross-fade transitions (`0.35s`):**
   - Blend the last `0.35s` of Scene `i` into the first `0.35s` of Scene `i+1` using a subtle alpha cross-fade (no jarring hard cuts).
3. **High-readability active captions (1:1 parity):**
   - Group real `WordCue`s into natural **8–12 word** phrases breaking cleanly at punctuation (`.` `,` `;` `?` `:`).
   - Emit the exact same timestamps to `captions.srt` (`mov_text`), `captions.vtt` (sidecar), **and** the floating white subtitle bar in the video.
   - Gently highlight the **currently spoken word** in Cobalt (`#0056D2`) inside the subtitle bar for effortless eye-tracking while reading.
4. **Cumulative-rounding frame lock & final mux:**
   - Track exact `target_end_frame = round(global_end_s * RENDER_FPS)` so cumulative rounding drift never exceeds **`±1 frame (±66ms)`**.
   - Final mux:
     ```bash
     ffmpeg -y -i silent.mp4 -i narration_full.mp3 -i captions.srt \
       -map 0:v:0 -map 1:a:0 -map 2:s:0 \
       -vsync cfr -r 24 -c:v libx264 -profile:v high -level 4.0 -pix_fmt yuv420p -preset veryfast -crf 21 \
       -af "aresample=async=1:first_pts=0" -c:a aac -b:a 128k \
       -c:s mov_text -movflags +faststart chapter.mp4
     ```
   - Export **`poster.png`** from the opening title card (`t = 1.2s`) so `VideoLessonPlayer.tsx` displays an instant crisp thumbnail before playback starts.

---

### Phase 5 — Performance, Caching & Isolated Media Worker
1. **Separate `media-worker` service:**
   - Move video rendering out of the synchronous `connectors` HTTP process into an isolated worker queue (Redis/ARQ or dedicated worker container, `concurrency = 1–2`).
   - Eliminates the `177%` CPU spike that caused concurrent `edge-tts` timeouts.
2. **Content-hash scene cache:**
   - Cache each rendered scene clip & audio by `sha256(scene_json + voice + theme_version)`.
   - Editing or retrying one scene re-renders **only that scene** instead of the entire 3-minute chapter.
3. **Single-TTS generation:**
   - In `TeachingAgent.py`, skip separate pre-TTS for `output_format == "video"`; let the video pipeline synthesize once and return `(mp4, vtt, poster, audio, duration)`.
4. **Live progress events:**
   - Report per-scene status (`Scene 2/6 — synthesizing narration`, `Scene 4/6 — rendering animation`) so the UI shows real progress instead of a generic elapsed timer.

---

### Phase 6 — Automated Quality Gate (Before Marking Video "Ready")
Run an automated post-render check on every generated MP4:
- [ ] **Codec & web compatibility:** `h264` (`yuv420p`), `aac` (`24/48 kHz`), `mov_text`, `moov` atom at front (`faststart`).
- [ ] **A/V duration parity:** `abs(video_duration - audio_duration) <= 0.25s`, and `video_duration >= 180.0s`.
- [ ] **Scene boundary lock:** Every scene start matches its audio start within **`±0.08s`**.
- [ ] **Caption sync:** First/last `WordCue` matches real audio onset/offset within **`±0.25s`**.
- [ ] **Audio health:** No clipping (`peak < -1.0 dBFS`), loudness within **`-16 ± 2 LUFS`**, no unintended mid-video silence `> 2.5s`.
- [ ] **Visual layout sanity:** All wrapped text fits within card bounds (no truncation/overlap).
- [ ] **Poster generated:** `poster.png` exists and is non-empty.

---

## 5. Rollout Roadmap & Effort Estimate

| Phase | Deliverable | Files | Est. Effort |
|---|---|---|---|
| **Phase 1** | `Inter` + `JetBrains Mono` fonts, `title`/`code`/`recap` templates, strict storyboard validator | `Dockerfile`, `video_generator.py` | 1 day |
| **Phase 2** | Per-scene `edge-tts` + `WordBoundary` cues + `-16 LUFS` mastering + real RMS waveform | `tts.py`, `video_generator.py` | 0.5 day |
| **Phase 3–4** | Audio-driven `TimedScene` timeline, zero silent stretch, cross-fade transitions, active-word subtitles, CFR mux + `poster.png` | `video_generator.py` | 1 day |
| **Phase 5** | Content-hash scene cache, single-TTS flow, isolated `media-worker` + live scene progress | `TeachingAgent.py`, `docker-compose.yml` | 1–1.5 days |
| **Phase 6** | Automated QA gate + uneven-scene drift unit tests + 3-min watch-through in Chrome & VLC | `test_video_generator.py` | 0.5 day |
| **Total** | | | **~4–4.5 focused days** |

### Manual Acceptance Checklist (After Build)
- [ ] Watch a freshly generated 3-minute chapter video start-to-finish in Chrome & VLC.
- [ ] Scrub randomly to `0:45`, `1:30`, `2:15`, `2:45` — audio, visual cards, code highlight, and white subtitle bar stay perfectly locked.
- [ ] Confirm **Andrew** and **Ava** sound equally clear and balanced in volume (`-16 LUFS`).
- [ ] Confirm concurrent course generation does **not** degrade `audio` lessons to `text` via CPU contention.
