# Custom AI Marketing Outro Video (`marketing_outro.mp4`)

Drop your **5-second 1080p AI-generated outro video** (e.g. from **Veo 3**, Runway, or Kling) here as:

```
Connectors/assets/marketing_outro.mp4
```

`Connectors/jinvexa/video_generator.py` automatically detects this file (`JINVEXA_OUTRO_VIDEO_PATH`), normalizes it to **1920×1080 · 30 fps · stereo AAC**, and appends it seamlessly after every YouTube Series video (Intro + Lessons 1..N). If this file is absent, the renderer falls back cleanly to its built-in 5-second light-theme outro card.

## Ready-to-Use Veo 3 Prompt (YouTube-Themed · 5 seconds · 16:9 · 1080p)

> High-end, commercial-grade 5-second YouTube outro motion-graphics animation, 16:9, 1080p, 30fps. Crisp pure white background (#FFFFFF) with subtle soft warm-grey studio depth (#F9F9F9) and faint floating YouTube-red (#FF0000) geometric light accents softly blurred at the edges. Centered bold charcoal (#0F0F0F) kinetic typography snaps in smoothly: "Like. Share. Subscribe." Below it, three sleek YouTube-style rounded pill buttons animate in sequentially with soft elevation shadows: a crisp white "LIKE" pill with a thumbs-up micro-pop turning charcoal, a white "SHARE" pill with a smooth curved arrow sweep, and a vibrant YouTube Red (#FF0000) "SUBSCRIBE" pill that compresses gently as if clicked, bursts a subtle ring ripple, flips to "SUBSCRIBED", and chimes a tiny notification bell icon with a crisp shake. In the final two seconds, a clean floating white card with a sharp YouTube Red top hairline slides smoothly upward displaying ultra-clean modern sans-serif text: "Visit Jinvexa for personalised and professional courses & studies" above a bold red-tinted link pill reading "your-jinvexa-domain.com". Sound design: punchy soft pop on each button, crisp mechanical click on Subscribe, bright bell ding, and a warm, uplifting modern chime fade-out. Ultra-sharp Apple/YouTube Creator Studio polish, smooth easing curves, zero clutter, no dark background, no stock people, no watermarks.
