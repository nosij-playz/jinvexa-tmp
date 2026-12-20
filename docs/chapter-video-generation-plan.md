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

The renderer limits scene count, selects a reusable concept, flow, comparison, chart or network template, and schedules scenes and captions against narration. New lesson scripts request at least 350 spoken words for natural narration length. A media duration floor guarantees an audio file of at least 150 seconds and a video of at least 180 seconds: FFmpeg pads short legacy or unusually short audio with trailing silence, then keeps the visual chapter running to three minutes. Captions remain aligned with the spoken portion. The existing lesson remains available if video rendering fails.

## Phase 2 — Build end to end

- Connectors owns the renderer because it already owns TTS and the FILES client.
- Existing audio is reused. Text-only lessons receive narration through the same TTS service so every generated lesson can receive a narrated video.
- MP4 and WebVTT are stored in FILES under `videos` and `captions`. The course manifest records both paths and video status.
- The learner API exposes videos and captions through authenticated media routes. The classroom and syllabus show video availability; the course card reports its video chapter count.
- Video failure is isolated per lesson and does not discard the text or audio output.
- Short narration audio is padded and the updated MP3 replaces the chapter's FILES audio artifact. The MP4 has a 180 second floor; the manifest reports audio and video durations.

## Phase 3 — Test end to end

1. Validate scene planning with Markdown headings, lists, empty sections and long scripts; ensure scene count stays bounded and no supplied narration is dropped.
2. Render a short sample with narration; verify MP4 container, H.264 video, AAC audio, the 150 second audio floor, the 180 second video floor, caption track and sidecar WebVTT.
3. Exercise the Connectors render endpoint with and without existing audio; verify files land in the correct FILES categories and repeat requests produce stable artifact names.
4. Generate a course through the normal teaching route; verify every manifest chapter has video status and successful chapters have video/caption paths.
5. Sign in as the owning learner, load curriculum, play a chapter video, select captions, and verify that another learner cannot fetch the protected media.
6. Force a TTS or FFmpeg failure and verify the course still returns readable lessons and preserves existing audio when available.

## Current run status

- **Passed:** `python -m unittest Connectors.tests.test_video_generator -v` (2 tests). A short source audio was padded to at least 150 seconds; ffprobe confirmed at least 150 seconds of AAC and 180 seconds of H.264 in the rendered MP4.
- **Passed:** Python compilation of the changed renderer, connector route and teaching agent.
- **Passed:** Rebuilt connector, agent and app images; services became healthy.
- **Passed:** Live `/jinvexa/video/render` request with 3-second source audio. The endpoint replaced its FILES audio artifact with a 150.05-second narration file, returned a 180-second MP4, and stored both video and captions. Temporary files were removed.
- **Previously passed:** Frontend production build and unauthenticated app media route checks.
- **Not yet verified:** Full course generation, no-existing-audio/TTS path, signed-in playback/caption selection and cross-learner ownership denial.
