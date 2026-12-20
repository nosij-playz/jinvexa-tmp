# Chapter video generation plan and implementation

## Phase 1 — Plan the flow

Each generated lesson already has authored text and may have Edge TTS narration. Video generation uses those chapter assets instead of asking an AI to generate executable animation code:

```mermaid
flowchart LR
  A[TeachingAgent: lesson text] --> B{Existing narration?}
  B -->|yes| C[Reuse audio file]
  B -->|no| D[Connectors TTS]
  D --> E[FILES audio]
  C --> F[Structured scene planner]
  E --> F
  A --> F
  F --> G[Reusable Pillow visual templates]
  G --> H[FFmpeg H.264 MP4 + AAC]
  F --> I[Timed WebVTT captions]
  H --> J[FILES videos]
  I --> K[FILES captions]
  J --> L[Manifest: video_url]
  K --> L
  L --> M[Authenticated course and classroom player]
```

The renderer limits scene count, selects a reusable concept, flow, comparison, chart or network template, and schedules scenes and captions against the real narration duration. FFmpeg renders a 1280×720, 24 fps H.264 video. The existing lesson remains available if video rendering fails.

## Phase 2 — Build end to end

- Connectors owns the renderer because it already owns TTS and the FILES client.
- Existing audio is reused. Text-only lessons receive narration through the same TTS service so every generated lesson can receive a narrated video.
- MP4 and WebVTT are stored in FILES under `videos` and `captions`. The course manifest records both paths and video status.
- The learner API exposes videos and captions through authenticated media routes. The classroom and syllabus show video availability; the course card reports its video chapter count.
- Video failure is isolated per lesson and does not discard the text or audio output.

## Phase 3 — Test end to end

1. Validate scene planning with Markdown headings, lists, empty sections and long scripts; ensure scene count stays bounded and no supplied narration is dropped.
2. Render a short sample with narration; verify MP4 container, H.264 video, AAC audio, duration, caption track and sidecar WebVTT.
3. Exercise the Connectors render endpoint with and without existing audio; verify files land in the correct FILES categories and repeat requests produce stable artifact names.
4. Generate a course through the normal teaching route; verify every manifest chapter has video status and successful chapters have video/caption paths.
5. Sign in as the owning learner, load curriculum, play a chapter video, select captions, and verify that another learner cannot fetch the protected media.
6. Force a TTS or FFmpeg failure and verify the course still returns readable lessons and preserves existing audio when available.

## Current run status

- **Passed:** `python -m unittest discover -s Connectors/tests -v` (2 tests), including a real FFmpeg render and ffprobe checks for H.264, AAC and embedded `mov_text` captions, plus WebVTT output.
- **Passed:** Python compilation of the changed backend modules.
- **Passed:** `npm.cmd run build` and the frontend production image build.
- **Passed:** Local Docker stack rebuilt and healthy with Pillow and FFmpeg installed.
- **Passed:** Live POST to `/jinvexa/video/render` using an audio asset in FILES; confirmed MP4 and WebVTT were written to their FILES categories and readable. Test artifacts were removed.
- **Passed:** Unauthenticated requests to the app video and caption routes returned HTTP 401.
- **Not yet verified:** Full course generation through the normal teaching route, the no-existing-audio/TTS branch, authenticated learner playback/caption selection, and cross-learner ownership denial. These require a signed-in learner account and a full course-generation run. Do not treat component integration as proof of that full learner journey.
