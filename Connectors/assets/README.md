# Custom AI Marketing Outro Video (`marketing_outro.mp4`)

Drop your **5-second 1080p AI-generated outro video** (e.g. from **Veo 3**, Runway, or Kling) here as:

```
Connectors/assets/marketing_outro.mp4
```

`Connectors/jinvexa/video_generator.py` automatically detects this file (`JINVEXA_OUTRO_VIDEO_PATH`), normalizes it to **1920×1080 · 30 fps · stereo AAC**, and appends it seamlessly after every YouTube Series video (Intro + Lessons 1..N). If this file is absent, the renderer falls back cleanly to its built-in 5-second light-theme outro card.

## Ready-to-Use Veo 3 Prompt (5 seconds, 16:9, 1080p)

> Minimalist, high-end SaaS motion-graphics outro video on a pure crisp white background with ultra-soft ice-blue ambient light in the top-right corner, 16:9, 1080p, 30fps, 5 seconds. Smooth glassmorphic cobalt-blue (#0056D2) rounded pills animate in sequentially with soft drop shadows: "LIKE", "SHARE", and a highlighted blue "SUBSCRIBE" button with a crisp gentle click ripple and subtle sparkle. Below them, a sleek clean white card slides upward showing clean sans-serif text: "Visit Jinvexa for personalised and professional courses & studies" with a soft cobalt accent underline. Subtle, uplifting modern electronic chime sound design. Calm, confident, Apple/Linear/Stripe commercial quality. Zero clutter, no dark background, no stock people.
