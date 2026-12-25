"""White/light-theme animated motion-graphics video renderer for Jinvexa courses.

Renders crisp, eye-pleasing, editorial-quality 1280x720 H.264 MP4 learning videos
using a pure white/alabaster canvas, soft ambient shadows, calm learning accents,
and smooth frame-by-frame educational animations piped directly into FFmpeg:

- `flow`: Sequential step cards that slide/fade in, draw connecting arrows, and
  pulse a live data packet from step 1 -> 2 -> 3 with active spotlight elevation.
- `network`: Layered system architecture with curved Bezier connections that draw
  progressively and animate flowing signal dots from INPUT -> PROCESS -> OUTPUT.
- `compare`: Symmetrical side-by-side comparison cards with a crisp circular VS
  badge and staggered takeaway bullets.
- `chart`: Clean gridlined bar chart with staggered upward growth, live count-up
  percentage labels, and an animated emerald trend arrow.
- `concept`: Editorial learning takeaway cards with geometric icon badges,
  top color accents, and a gentle narration-synced active spotlight.

Public API is strictly preserved:
- `probe_audio_duration(audio_path)`
- `ensure_minimum_audio_duration(audio_bytes)`
- `plan_scenes(lesson_text, chapter_title, max_scenes=7)`
- `render_chapter_video(lesson_text, course_title, chapter_title, audio_bytes, narration_duration_seconds=None)`
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from PIL import Image, ImageDraw, ImageFilter, ImageFont


WIDTH = 1280
HEIGHT = 720
OUTPUT_WIDTH = 1920
OUTPUT_HEIGHT = 1080
FPS = 30
RENDER_FPS = 30  # Native 1:1 30 fps rendering (zero frame-duplication judder)
DEFAULT_MARKETING_URL = os.getenv("JINVEXA_MARKETING_URL", "https://your-jinvexa-domain.com")
DEFAULT_OUTRO_VIDEO_PATH = Path(os.getenv("JINVEXA_OUTRO_VIDEO_PATH", "/app/Connectors/assets/marketing_outro.mp4"))
MIN_AUDIO_DURATION_SECONDS = 150.0
MIN_VIDEO_DURATION_SECONDS = 180.0
TARGET_CHAPTER_DURATION_SECONDS = max(MIN_AUDIO_DURATION_SECONDS, MIN_VIDEO_DURATION_SECONDS)

# 100% White / Light Editorial Learning Palette (eye-pleasing, WCAG AA contrast)
BG_TOP = (255, 255, 255)          # Pure crisp white
BG_BOTTOM = (244, 247, 252)       # Ultra-soft cool alabaster
DOT_COLOR = (224, 232, 242)       # Subtle drafting dot grid
AMBIENT_BLUE = (224, 239, 255)    # Soft top-right ice blue glow
AMBIENT_TEAL = (221, 247, 242)    # Soft bottom-left mint glow

INK_TITLE = (15, 23, 42)          # Slate 900
INK_BODY = (51, 65, 85)           # Slate 700
INK_MUTED = (100, 116, 139)       # Slate 500
INK_FAINT = (148, 163, 184)       # Slate 400
BORDER_LIGHT = (226, 232, 240)    # Slate 200
BORDER_SUBTLE = (241, 245, 249)   # Slate 100
WHITE = (255, 255, 255)

# Calm, professional accent tokens
ACCENT_BLUE = (0, 86, 210)        # Primary Jinvexa Cobalt
ACCENT_BLUE_SOFT = (239, 246, 255)
ACCENT_BLUE_RING = (191, 219, 254)

ACCENT_TEAL = (13, 148, 136)      # Emerald Teal
ACCENT_TEAL_SOFT = (240, 253, 250)
ACCENT_TEAL_RING = (153, 246, 228)

ACCENT_INDIGO = (79, 70, 229)     # Calm Indigo
ACCENT_INDIGO_SOFT = (238, 242, 255)
ACCENT_INDIGO_RING = (199, 210, 254)

ACCENT_AMBER = (217, 119, 6)      # Warm Amber highlight
ACCENT_AMBER_SOFT = (255, 251, 235)
ACCENT_AMBER_RING = (253, 230, 138)

PALETTE_CYCLE = [
    (ACCENT_BLUE, ACCENT_BLUE_SOFT, ACCENT_BLUE_RING),
    (ACCENT_TEAL, ACCENT_TEAL_SOFT, ACCENT_TEAL_RING),
    (ACCENT_INDIGO, ACCENT_INDIGO_SOFT, ACCENT_INDIGO_RING),
    (ACCENT_AMBER, ACCENT_AMBER_SOFT, ACCENT_AMBER_RING),
]


@dataclass(frozen=True)
class VideoTheme:
    name: str
    bg_top: tuple[int, int, int]
    bg_bottom: tuple[int, int, int]
    ambient_primary: tuple[int, int, int]
    ambient_secondary: tuple[int, int, int]
    accent: tuple[int, int, int]
    accent_soft: tuple[int, int, int]
    accent_ring: tuple[int, int, int]
    dot_color: tuple[int, int, int]


THEMES: dict[str, VideoTheme] = {
    "cobalt": VideoTheme(
        "cobalt", (255, 255, 255), (244, 247, 252),
        (224, 239, 255), (221, 247, 242),
        ACCENT_BLUE, ACCENT_BLUE_SOFT, ACCENT_BLUE_RING, (224, 232, 242),
    ),
    "teal": VideoTheme(
        "teal", (255, 255, 255), (242, 250, 248),
        (204, 251, 241), (224, 242, 254),
        ACCENT_TEAL, ACCENT_TEAL_SOFT, ACCENT_TEAL_RING, (214, 235, 231),
    ),
    "indigo": VideoTheme(
        "indigo", (255, 255, 255), (245, 244, 254),
        (224, 231, 255), (224, 242, 254),
        ACCENT_INDIGO, ACCENT_INDIGO_SOFT, ACCENT_INDIGO_RING, (226, 225, 244),
    ),
    "amber": VideoTheme(
        "amber", (255, 255, 255), (253, 250, 243),
        (254, 243, 199), (224, 242, 254),
        ACCENT_AMBER, ACCENT_AMBER_SOFT, ACCENT_AMBER_RING, (238, 230, 214),
    ),
}


def select_theme(course_title: str = "", chapter_title: str = "", theme_name: str | None = None) -> VideoTheme:
    """Pick a distinct light editorial theme automatically from course subject (or explicit override)."""
    if theme_name and theme_name.lower() in THEMES:
        return THEMES[theme_name.lower()]
    text = f"{course_title} {chapter_title}".lower()
    if any(k in text for k in ("design", "ux", "product", "leadership", "business", "marketing", "finance", "hr", "communication")):
        return THEMES["amber"]
    if any(k in text for k in ("machine learning", "data", "ai", "biology", "health", "psychology", "analytics", "statistics", "ml", "science")):
        return THEMES["teal"]
    if any(k in text for k in ("strategy", "security", "cloud", "governance", "compliance", "law", "ethics", "management")):
        return THEMES["indigo"]
    if any(k in text for k in ("system", "distributed", "database", "algorithm", "backend", "api", "python", "code", "engineering", "network")):
        return THEMES["cobalt"]
    keys = ("cobalt", "teal", "indigo", "amber")
    idx = sum(ord(ch) for ch in text) % len(keys) if text.strip() else 0
    return THEMES[keys[idx]]


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if value < lo else (hi if value > hi else value)


def _ease_out_cubic(t: float) -> float:
    t = _clamp(t)
    return 1.0 - (1.0 - t) ** 3


def _ease_out_back(t: float, overshoot: float = 1.35) -> float:
    t = _clamp(t)
    return 1.0 + (overshoot + 1.0) * (t - 1.0) ** 3 + overshoot * (t - 1.0) ** 2


def _mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = _clamp(t)
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def _rgba(rgb: tuple[int, int, int], alpha: float) -> tuple[int, int, int, int]:
    return (rgb[0], rgb[1], rgb[2], int(round(_clamp(alpha) * 255)))


def probe_audio_duration(audio_path: Path) -> float:
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path),
        ],
        check=True, capture_output=True, text=True, timeout=30,
    )
    duration = float(probe.stdout.strip())
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Narration audio duration could not be determined")
    return duration


def ensure_minimum_audio_duration(audio_bytes: bytes) -> tuple[bytes, float, float]:
    """Normalize loudness (-16 LUFS, 20ms fade-in) and pad with trailing silence to 180s."""
    if not audio_bytes:
        raise ValueError("Narration audio is required")
    with tempfile.TemporaryDirectory(prefix="jinvexa-audio-floor-") as temp:
        root = Path(temp)
        source = root / "source-audio"
        padded = root / "narration.mp3"
        source.write_bytes(audio_bytes)
        original_duration = probe_audio_duration(source)
        # Apply gentle broadcast loudness normalization and a 20ms micro fade-in.
        # Keep the 180s minimum floor when narration is shorter.
        filters = "loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.02"
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
        ]
        if original_duration < TARGET_CHAPTER_DURATION_SECONDS:
            filters = f"{filters},apad=whole_dur={TARGET_CHAPTER_DURATION_SECONDS}"
            cmd.extend(["-af", filters, "-t", str(TARGET_CHAPTER_DURATION_SECONDS)])
        else:
            cmd.extend(["-af", filters])
        cmd.extend(["-vn", "-codec:a", "libmp3lame", "-b:a", "96k", str(padded)])
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)
        final_duration = probe_audio_duration(padded)
        if final_duration + 0.25 < MIN_AUDIO_DURATION_SECONDS:
            raise RuntimeError(f"Audio duration floor failed: {final_duration:.2f}s")
        return padded.read_bytes(), original_duration, final_duration


@dataclass(frozen=True)
class Scene:
    title: str
    narration: str
    visual_type: str
    chart_values: tuple[float, ...] = ()
    code_snippet: str = ""


def _plain_text(markdown: str) -> str:
    text = re.sub(r"```[\s\S]*?```", " ", markdown or "")
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\d+[.)]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*_`>#]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def plan_scenes(lesson_text: str, chapter_title: str, max_scenes: int = 7) -> list[Scene]:
    """Build a bounded scene plan from headings and sentences."""
    sections: list[tuple[str, str]] = []
    heading = chapter_title.strip() or "Chapter"
    body: list[str] = []
    for line in (lesson_text or "").splitlines():
        match = re.match(r"^\s*#{1,6}\s+(.+?)\s*$", line)
        if match:
            if body:
                sections.append((heading, "\n".join(body)))
                body = []
            heading = _plain_text(match.group(1))[:90] or heading
        elif line.strip():
            body.append(line.rstrip())
    if body:
        sections.append((heading, "\n".join(body)))
    if not sections:
        sections = [(chapter_title or "Chapter", lesson_text or "")]

    raw: list[Scene] = []
    for section_title, section_text in sections:
        sentences = [
            part.strip()
            for part in re.split(r"(?<=[.!?])\s+", _plain_text(section_text))
            if part.strip()
        ]
        groups = [sentences[i:i + 3] for i in range(0, len(sentences), 3)] or [[section_text.strip()]]
        for group_index, group in enumerate(groups):
            narration = " ".join(group).strip()
            if not narration:
                continue
            title = (
                section_title
                if group_index == 0
                else (
                    group[0][:68].rsplit(" ", 1)[0]
                    if len(group[0]) > 68
                    else group[0]
                )
            )
            lowered = narration.lower()
            title_lower = title.lower()
            code_match = re.search(r"```[^\n]*\n([\s\S]*?)```", section_text)
            code_snippet = code_match.group(1).strip() if code_match else ""
            percentages = tuple(float(value) for value in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)\s*%", narration))
            if code_snippet and group_index == 0:
                visual = "code"
            elif any(word in title_lower for word in ("recap", "summary", "takeaway", "conclusion", "review", "checklist")):
                visual = "recap"
            elif len(percentages) >= 2:
                visual = "chart"
            elif any(word in title_lower for word in ("vs", "versus", "compare", "comparison", "trade-off", "tradeoff", "difference")):
                visual = "compare"
            elif any(word in title_lower for word in ("flow", "step", "pipeline", "lifecycle", "workflow", "process", "journey")):
                visual = "flow"
            elif any(word in title_lower for word in ("architecture", "network", "topology", "cluster", "serving", "diagram")):
                visual = "network"
            elif any(word in lowered for word in ("versus", "vs.", "trade-off", "on the other hand", "whereas", "in contrast")):
                visual = "compare"
            elif any(word in lowered for word in ("step by step", "first,", "second,", "finally,", "pipeline", "workflow")):
                visual = "flow"
            elif any(word in lowered for word in ("topology", "gateway", "load balancer", "consensus ring", "neural network", "microservices")):
                visual = "network"
            else:
                visual = "concept"
            raw.append(Scene(title[:90], narration, visual, percentages[:6], code_snippet if visual == "code" else ""))

    def _dedupe_visuals(items: list[Scene]) -> list[Scene]:
        """Prevent consecutive/repetitive diagrams with chapter-seeded rotation."""
        if len(items) <= 1:
            return items
        seed_bytes = hashlib.sha256(f"{chapter_title}|{lesson_text[:120]}".encode("utf-8")).digest()
        base_fallbacks = ("concept", "flow", "compare", "network")
        shift = seed_bytes[0] % len(base_fallbacks)
        fallbacks = base_fallbacks[shift:] + base_fallbacks[:shift]

        out: list[Scene] = []
        used_counts: dict[str, int] = {}
        for idx, sc in enumerate(items):
            vt = sc.visual_type
            prev_vt = out[-1].visual_type if out else None
            # Keep explicit code/recap/chart when data matches; diversify everything else if repeated
            # or if the opening scene would always default to the same template.
            if vt not in ("code", "recap", "chart") and (
                vt == prev_vt
                or used_counts.get(vt, 0) >= 2
                or (idx == 0 and vt == "concept" and (seed_bytes[1] % 2 == 1) and len(items) >= 4)
            ):
                candidates = [c for c in fallbacks if c != prev_vt]
                rot = seed_bytes[(idx + 1) % len(seed_bytes)] % len(candidates)
                rotated = candidates[rot:] + candidates[:rot]
                rotated.sort(key=lambda c: used_counts.get(c, 0))
                vt = rotated[0]
            out.append(Scene(sc.title, sc.narration, vt, sc.chart_values, sc.code_snippet))
            used_counts[vt] = used_counts.get(vt, 0) + 1
        return out

    if len(raw) <= max_scenes:
        planned = raw or [Scene(chapter_title or "Chapter", _plain_text(lesson_text) or "Lesson overview", "concept")]
        return _dedupe_visuals(planned)

    merged: list[Scene] = []
    for index in range(max_scenes):
        start = round(index * len(raw) / max_scenes)
        end = round((index + 1) * len(raw) / max_scenes)
        chunk = raw[start:max(end, start + 1)]
        merged.append(Scene(
            chunk[0].title,
            " ".join(scene.narration for scene in chunk),
            chunk[0].visual_type,
            tuple(value for scene in chunk for value in scene.chart_values)[:6],
            next((scene.code_snippet for scene in chunk if scene.code_snippet), ""),
        ))
    return _dedupe_visuals(merged)


_FONT_CACHE: dict[tuple[int, bool], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    if bold:
        paths = [
            "/usr/share/fonts/truetype/inter/Inter-Bold.ttf",
            "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
    else:
        paths = [
            "/usr/share/fonts/truetype/inter/Inter-Regular.ttf",
            "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    loaded: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None
    for path in paths:
        try:
            loaded = ImageFont.truetype(path, size=size)
            break
        except OSError:
            continue
    if loaded is None:
        loaded = ImageFont.load_default()
    _FONT_CACHE[key] = loaded
    return loaded


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    line = ""
    for word in words:
        candidate = f"{line} {word}".strip()
        if line and draw.textlength(candidate, font=font) > max_width:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    return lines


def _extract_points(scene: Scene, count: int = 3) -> list[str]:
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", scene.narration) if s.strip()]
    if not parts:
        return [scene.title] * count
    cleaned = []
    for p in parts[:count]:
        p = p.rstrip(".")
        if len(p) > 120:
            p = p[:117].rsplit(" ", 1)[0] + "..."
        cleaned.append(p)
    while len(cleaned) < count:
        cleaned.append(cleaned[-1])
    return cleaned


def _build_base_canvas(theme: VideoTheme | None = None) -> Image.Image:
    """Create the reusable crisp white/light editorial canvas with theme-matched dot grid & soft glows."""
    th = theme or THEMES["cobalt"]
    base = Image.new("RGBA", (WIDTH, HEIGHT), (*th.bg_top, 255))
    draw = ImageDraw.Draw(base)

    # Subtle vertical pure-white -> theme alabaster gradient
    for y in range(HEIGHT):
        t = y / float(HEIGHT - 1)
        rgb = _mix_rgb(th.bg_top, th.bg_bottom, t)
        draw.line((0, y, WIDTH, y), fill=(*rgb, 255))

    # Ultra-soft ambient corner washes (separate colored transparent layers prevent dark blur halo!)
    primary_glow = Image.new("RGBA", (WIDTH, HEIGHT), (*th.ambient_primary, 0))
    pgdraw = ImageDraw.Draw(primary_glow)
    pgdraw.ellipse((WIDTH - 420, -240, WIDTH + 220, 400), fill=(*th.ambient_primary, 155))
    primary_glow = primary_glow.filter(ImageFilter.GaussianBlur(radius=95))
    base = Image.alpha_composite(base, primary_glow)

    secondary_glow = Image.new("RGBA", (WIDTH, HEIGHT), (*th.ambient_secondary, 0))
    sgdraw = ImageDraw.Draw(secondary_glow)
    sgdraw.ellipse((-240, HEIGHT - 340, 380, HEIGHT + 240), fill=(*th.ambient_secondary, 130))
    secondary_glow = secondary_glow.filter(ImageFilter.GaussianBlur(radius=95))
    base = Image.alpha_composite(base, secondary_glow)

    # Whisper-light architectural dot grid in the middle zone
    dot_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(dot_layer)
    spacing = 36
    for y in range(96, HEIGHT - 96, spacing):
        for x in range(54, WIDTH - 54, spacing):
            ddraw.ellipse((x - 1, y - 1, x + 1, y + 1), fill=(*th.dot_color, 145))
    base = Image.alpha_composite(base, dot_layer)

    # Crisp thin top brand hairline
    tdraw = ImageDraw.Draw(base)
    tdraw.rectangle((0, 0, WIDTH, 4), fill=(*th.accent, 255))
    return base


_SHADOW_CACHE: dict[tuple[int, int, int, int, int], Image.Image] = {}


def _draw_shadowed_card(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    radius: int = 20,
    fill: tuple[int, int, int, int] = (*WHITE, 255),
    outline: tuple[int, int, int, int] = (*BORDER_LIGHT, 255),
    outline_width: int = 2,
    shadow_alpha: float = 0.08,
    shadow_offset_y: int = 10,
    shadow_blur: int = 14,
) -> None:
    """Composite a crisp white card with a cached soft ambient drop shadow (fast + zero halo)."""
    x0, y0, x1, y1 = box
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    pad = shadow_blur * 2 + 12
    if shadow_alpha > 0.005:
        key = (w, h, radius, shadow_offset_y, shadow_blur)
        shadow_base = _SHADOW_CACHE.get(key)
        if shadow_base is None:
            shadow_base = Image.new("RGBA", (w + pad * 2, h + pad * 2), (148, 163, 184, 0))
            sdraw = ImageDraw.Draw(shadow_base)
            sdraw.rounded_rectangle(
                (pad, pad + shadow_offset_y, pad + w, pad + h + shadow_offset_y),
                radius=radius,
                fill=(100, 116, 139, 255),
            )
            shadow_base = shadow_base.filter(ImageFilter.GaussianBlur(radius=shadow_blur))
            if len(_SHADOW_CACHE) < 64:
                _SHADOW_CACHE[key] = shadow_base
        shadow_img = shadow_base.copy()
        alpha_band = shadow_img.getchannel("A").point(lambda a: int(round(a * _clamp(shadow_alpha))))
        shadow_img.putalpha(alpha_band)
        canvas.alpha_composite(shadow_img, (x0 - pad, y0 - pad))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=outline_width)


def _draw_icon(
    draw: ImageDraw.ImageDraw,
    kind: str,
    cx: int,
    cy: int,
    color: tuple[int, int, int],
    alpha: float = 1.0,
) -> None:
    """Draw clean minimal geometric learning icons (no Unicode glyph issues)."""
    c = _rgba(color, alpha)
    if kind == "layers":
        draw.polygon([(cx, cy - 10), (cx + 12, cy - 4), (cx, cy + 2), (cx - 12, cy - 4)], outline=c, width=2)
        draw.line([(cx - 12, cy + 3), (cx, cy + 9), (cx + 12, cy + 3)], fill=c, width=2)
        draw.line([(cx - 12, cy + 9), (cx, cy + 15), (cx + 12, cy + 9)], fill=c, width=2)
    elif kind == "target":
        draw.ellipse((cx - 11, cy - 11, cx + 11, cy + 11), outline=c, width=2)
        draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), outline=c, width=2)
        draw.ellipse((cx - 2, cy - 2, cx + 2, cy + 2), fill=c)
    elif kind == "check":
        draw.line([(cx - 9, cy + 1), (cx - 2, cy + 8), (cx + 10, cy - 7)], fill=c, width=3)
    elif kind == "bolt":
        draw.polygon(
            [(cx + 2, cy - 11), (cx - 7, cy + 2), (cx, cy + 2), (cx - 2, cy + 11), (cx + 7, cy - 2), (cx, cy - 2)],
            fill=c,
        )
    else:
        draw.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), outline=c, width=2)
        draw.line([(cx, cy - 4), (cx, cy + 4)], fill=c, width=2)
        draw.line([(cx - 4, cy), (cx + 4, cy)], fill=c, width=2)


def _bezier_point(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    u = 1.0 - t
    x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
    y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
    return (x, y)


def _draw_bezier_partial(
    draw: ImageDraw.ImageDraw,
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    progress: float,
    color: tuple[int, int, int, int],
    width: int = 3,
    steps: int = 28,
) -> None:
    progress = _clamp(progress)
    if progress <= 0.01:
        return
    count = max(2, int(round(steps * progress)))
    pts = [_bezier_point(p0, p1, p2, p3, (i / steps) * progress) for i in range(count + 1)]
    draw.line(pts, fill=color, width=width, joint="curve")


def _draw_header(
    canvas: Image.Image,
    course_title: str,
    scene_index: int,
    total_scenes: int,
    global_t: float,
    speaking: bool,
    theme: VideoTheme | None = None,
) -> None:
    th = theme or THEMES["cobalt"]
    draw = ImageDraw.Draw(canvas)
    # Left: themed brand mark + uppercase course eyebrow
    draw.rounded_rectangle((64, 34, 86, 56), radius=6, fill=(*th.accent, 255))
    draw.ellipse((71, 41, 79, 49), fill=(*WHITE, 255))
    draw.text(
        (98, 45),
        (course_title or "JINVEXA LEARNING").upper()[:54],
        font=_font(15, True),
        fill=(*INK_MUTED, 255),
        anchor="lm",
    )

    # Right: subtle live speaking waveform + scene counter pill
    if speaking:
        wx = WIDTH - 178
        for i in range(4):
            wave = 0.35 + 0.65 * abs(math.sin(global_t * 5.2 + i * 1.15))
            bh = int(6 + wave * 14)
            y_mid = 45
            draw.rounded_rectangle(
                (wx + i * 7, y_mid - bh // 2, wx + i * 7 + 4, y_mid + bh // 2),
                radius=2,
                fill=(*th.accent, 220),
            )
    pill_box = (WIDTH - 134, 30, WIDTH - 64, 60)
    draw.rounded_rectangle(pill_box, radius=15, fill=(*th.accent_soft, 255), outline=(*th.accent_ring, 255), width=1)
    draw.text(
        ((pill_box[0] + pill_box[2]) // 2, 45),
        f"{scene_index + 1:02d} / {total_scenes:02d}",
        font=_font(14, True),
        fill=(*th.accent, 255),
        anchor="mm",
    )

    # Whisper-light divider line under header
    draw.line((64, 74, WIDTH - 64, 74), fill=(*BORDER_LIGHT, 180), width=1)


def _draw_title_block(
    canvas: Image.Image,
    scene: Scene,
    local_t: float,
) -> None:
    draw = ImageDraw.Draw(canvas)
    badge_map = {
        "flow": ("STEP-BY-STEP PROCESS", ACCENT_BLUE, ACCENT_BLUE_SOFT, ACCENT_BLUE_RING),
        "network": ("SYSTEM ARCHITECTURE", ACCENT_TEAL, ACCENT_TEAL_SOFT, ACCENT_TEAL_RING),
        "compare": ("KEY COMPARISON", ACCENT_INDIGO, ACCENT_INDIGO_SOFT, ACCENT_INDIGO_RING),
        "chart": ("DATA & INSIGHTS", ACCENT_BLUE, ACCENT_BLUE_SOFT, ACCENT_BLUE_RING),
        "code": ("CODE WALKTHROUGH", ACCENT_INDIGO, ACCENT_INDIGO_SOFT, ACCENT_INDIGO_RING),
        "recap": ("CHAPTER RECAP", ACCENT_TEAL, ACCENT_TEAL_SOFT, ACCENT_TEAL_RING),
        "concept": ("CORE CONCEPT", ACCENT_TEAL, ACCENT_TEAL_SOFT, ACCENT_TEAL_RING),
    }
    label, fg, bg, ring = badge_map.get(scene.visual_type, badge_map["concept"])

    p_badge = _ease_out_cubic(local_t / 0.55)
    bx = 64
    by = int(96 + (1.0 - p_badge) * 14)
    label_font = _font(12, True)
    tw = int(draw.textlength(label, font=label_font))
    pill = (bx, by, bx + tw + 26, by + 26)
    draw.rounded_rectangle(pill, radius=13, fill=_rgba(bg, p_badge), outline=_rgba(ring, p_badge), width=1)
    draw.ellipse((bx + 10, by + 10, bx + 16, by + 16), fill=_rgba(fg, p_badge))
    draw.text((bx + 22, by + 13), label, font=label_font, fill=_rgba(fg, p_badge), anchor="lm")

    p_title = _ease_out_cubic((local_t - 0.12) / 0.7)
    title_font = _font(40, True)
    title_lines = _wrap(draw, scene.title, title_font, WIDTH - 140)[:2]
    ty = int(134 + (1.0 - p_title) * 18)
    for line in title_lines:
        draw.text((64, ty), line, font=title_font, fill=_rgba(INK_TITLE, p_title))
        ty += 48

    # Animated cobalt accent underline drawing left -> right with clean descender clearance
    p_line = _ease_out_cubic((local_t - 0.4) / 0.65)
    if p_line > 0.01:
        lw = int(92 * p_line)
        draw.rounded_rectangle((64, ty + 14, 64 + lw, ty + 19), radius=3, fill=_rgba(fg, 0.92))


def _draw_flow_scene(
    canvas: Image.Image,
    points: Sequence[str],
    local_t: float,
    progress: float,
) -> None:
    cards = 3
    left, gap = 72, 46
    card_w = (WIDTH - left * 2 - gap * (cards - 1)) // cards
    base_y = 290
    card_h = 212
    active_idx = min(cards - 1, int(progress * cards))

    for i in range(cards):
        accent, soft, ring = PALETTE_CYCLE[i % len(PALETTE_CYCLE)]
        enter = _ease_out_cubic((local_t - (0.35 + i * 0.45)) / 0.75)
        if enter <= 0.01:
            continue
        is_active = i == active_idx and local_t > 1.8
        lift = 8 if is_active else 0
        x = left + i * (card_w + gap)
        y = int(base_y + (1.0 - enter) * 32 - lift)

        outline = (*accent, 210) if is_active else (*BORDER_LIGHT, int(255 * enter))
        _draw_shadowed_card(
            canvas,
            (x, y, x + card_w, y + card_h),
            radius=20,
            fill=(*WHITE, int(255 * enter)),
            outline=outline,
            outline_width=3 if is_active else 2,
            shadow_alpha=(0.14 if is_active else 0.07) * enter,
            shadow_offset_y=14 if is_active else 9,
            shadow_blur=18 if is_active else 12,
        )
        draw = ImageDraw.Draw(canvas)
        # Top rounded accent strip
        draw.rounded_rectangle((x + 22, y + 18, x + 76, y + 24), radius=3, fill=_rgba(accent, enter))

        # Step badge circle
        cx, cy = x + 38, y + 58
        draw.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), fill=_rgba(soft, enter), outline=_rgba(ring, enter), width=2)
        draw.text((cx, cy), f"{i + 1}", font=_font(16, True), fill=_rgba(accent, enter), anchor="mm")
        draw.text((cx + 28, cy), f"STEP {i + 1}", font=_font(12, True), fill=_rgba(INK_MUTED, enter), anchor="lm")

        # Body text
        body_font = _font(18)
        for li, line in enumerate(_wrap(draw, points[i], body_font, card_w - 44)[:4]):
            draw.text((x + 22, y + 96 + li * 26), line, font=body_font, fill=_rgba(INK_BODY, enter))

        # Animated connecting arrow + traveling data pulse between cards
        if i < cards - 1:
            arrow_p = _ease_out_cubic((local_t - (0.85 + i * 0.45)) / 0.55)
            if arrow_p > 0.02:
                sx = x + card_w + 4
                ex = x + card_w + gap - 6
                my = base_y + card_h // 2
                cur_x = sx + (ex - sx) * arrow_p
                draw.line((sx, my, cur_x, my), fill=_rgba(ACCENT_BLUE, 0.85 * arrow_p), width=4)
                if arrow_p > 0.8:
                    draw.polygon(
                        [(ex, my), (ex - 11, my - 7), (ex - 11, my + 7)],
                        fill=_rgba(ACCENT_BLUE, arrow_p),
                    )
                if local_t > 1.8:
                    pulse = (local_t * 0.9 - i * 0.35) % 1.0
                    px = sx + (ex - sx) * pulse
                    draw.ellipse((px - 5, my - 5, px + 5, my + 5), fill=(*ACCENT_TEAL, 235))


def _draw_network_scene(
    canvas: Image.Image,
    points: Sequence[str],
    local_t: float,
    progress: float,
) -> None:
    # Subtle outer white stage panel
    panel = (72, 268, WIDTH - 72, 536)
    p_panel = _ease_out_cubic((local_t - 0.15) / 0.6)
    _draw_shadowed_card(
        canvas,
        panel,
        radius=24,
        fill=(*WHITE, int(255 * p_panel)),
        outline=(*BORDER_LIGHT, int(255 * p_panel)),
        outline_width=2,
        shadow_alpha=0.07 * p_panel,
        shadow_offset_y=10,
        shadow_blur=16,
    )
    draw = ImageDraw.Draw(canvas)

    nodes = [
        (220, 382, ACCENT_BLUE, "INPUT"),
        (465, 326, ACCENT_TEAL, ""),
        (465, 438, ACCENT_TEAL, ""),
        (725, 312, ACCENT_INDIGO, ""),
        (725, 382, ACCENT_INDIGO, ""),
        (725, 452, ACCENT_INDIGO, ""),
        (955, 382, ACCENT_BLUE, ""),
        (1100, 382, ACCENT_TEAL, "OUTPUT"),
    ]
    edges = [
        (0, 1), (0, 2),
        (1, 3), (1, 4), (2, 4), (2, 5),
        (3, 6), (4, 6), (5, 6),
        (6, 7),
    ]

    # Curved Bezier edges drawing progressively
    for idx, (a, b) in enumerate(edges):
        ax, ay, _, _ = nodes[a]
        bx, by, _, _ = nodes[b]
        mx = (ax + bx) / 2.0
        edge_p = _ease_out_cubic((local_t - (0.35 + idx * 0.08)) / 0.7)
        _draw_bezier_partial(
            draw,
            (ax, ay), (mx, ay), (mx, by), (bx, by),
            edge_p,
            _rgba((148, 163, 184), 0.72),
            width=3,
        )
        # Continuous traveling data signal dots once edges are drawn
        if edge_p >= 0.99:
            pulse = (local_t * 0.55 + idx * 0.17) % 1.0
            sx, sy = _bezier_point((ax, ay), (mx, ay), (mx, by), (bx, by), pulse)
            dot_col = ACCENT_BLUE if idx % 2 == 0 else ACCENT_TEAL
            draw.ellipse((sx - 6, sy - 6, sx + 6, sy + 6), fill=_rgba(dot_col, 0.25))
            draw.ellipse((sx - 3, sy - 3, sx + 3, sy + 3), fill=_rgba(dot_col, 0.95))

    # Nodes popping in with spring overshoot
    active_col = int(progress * 4)
    col_xs = [220, 465, 725, 955, 1100]
    for ni, (nx, ny, col, _) in enumerate(nodes):
        np = _ease_out_back((local_t - (0.2 + ni * 0.07)) / 0.55, overshoot=1.15)
        if np <= 0.05:
            continue
        r = max(4, int(19 * np))
        is_lit = abs(nx - col_xs[min(active_col, len(col_xs) - 1)]) < 30
        if is_lit:
            draw.ellipse((nx - r - 9, ny - r - 9, nx + r + 9, ny + r + 9), fill=_rgba(col, 0.14))
        draw.ellipse((nx - r, ny - r, nx + r, ny + r), fill=_rgba(WHITE, 1.0), outline=_rgba(col, 1.0), width=4 if is_lit else 3)
        draw.ellipse((nx - r // 2 + 2, ny - r // 2 + 2, nx + r // 2 - 2, ny + r // 2 - 2), fill=_rgba(col, 0.92))

    # Layer labels along bottom inside panel
    labels = [(220, "INPUT"), (465, "PROCESS"), (725, "TRANSFORM"), (955, "SYNTHESIS"), (1100, "OUTPUT")]
    for lx, ltext in labels:
        lp = _ease_out_cubic((local_t - 0.8) / 0.5)
        draw.text((lx, 502), ltext, font=_font(12, True), fill=_rgba(INK_MUTED, lp), anchor="mm")


def _draw_compare_scene(
    canvas: Image.Image,
    points: Sequence[str],
    local_t: float,
    progress: float,
) -> None:
    card_w = 496
    card_h = 236
    base_y = 282
    gap = 144
    left_x = (WIDTH - (card_w * 2 + gap)) // 2
    right_x = left_x + card_w + gap

    configs = [
        (left_x, "OPTION A", ACCENT_BLUE, ACCENT_BLUE_SOFT, ACCENT_BLUE_RING, points[0], -1),
        (right_x, "OPTION B", ACCENT_TEAL, ACCENT_TEAL_SOFT, ACCENT_TEAL_RING, points[1], 1),
    ]
    active_side = 0 if progress < 0.5 else 1

    for idx, (tx, tag, fg, bg, ring, text, slide_dir) in enumerate(configs):
        enter = _ease_out_cubic((local_t - (0.3 + idx * 0.25)) / 0.75)
        if enter <= 0.01:
            continue
        x = int(tx + slide_dir * (1.0 - enter) * 44)
        is_active = idx == active_side and local_t > 1.5
        _draw_shadowed_card(
            canvas,
            (x, base_y, x + card_w, base_y + card_h),
            radius=22,
            fill=(*WHITE, int(255 * enter)),
            outline=(*fg, 210) if is_active else (*BORDER_LIGHT, int(255 * enter)),
            outline_width=3 if is_active else 2,
            shadow_alpha=(0.14 if is_active else 0.07) * enter,
            shadow_offset_y=12,
            shadow_blur=16,
        )
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle((x + 28, base_y + 24, x + 130, base_y + 52), radius=14, fill=_rgba(bg, enter), outline=_rgba(ring, enter))
        draw.text((x + 79, base_y + 38), tag, font=_font(12, True), fill=_rgba(fg, enter), anchor="mm")
        body_font = _font(20)
        for li, line in enumerate(_wrap(draw, text, body_font, card_w - 56)[:5]):
            draw.text((x + 28, base_y + 82 + li * 30), line, font=body_font, fill=_rgba(INK_BODY, enter))

    # Crisp circular VS badge in center
    vp = _ease_out_back((local_t - 0.65) / 0.55, overshoot=1.35)
    if vp > 0.05:
        cx, cy = WIDTH // 2, base_y + card_h // 2
        r = max(6, int(30 * vp))
        draw = ImageDraw.Draw(canvas)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*WHITE, 255), outline=(*ACCENT_INDIGO, 255), width=3)
        draw.text((cx, cy), "VS", font=_font(16, True), fill=(*ACCENT_INDIGO, 255), anchor="mm")


def _draw_chart_scene(
    canvas: Image.Image,
    points: Sequence[str],
    local_t: float,
    progress: float,
    chart_values: Sequence[float],
) -> None:
    panel = (72, 268, WIDTH - 72, 536)
    p_panel = _ease_out_cubic((local_t - 0.15) / 0.6)
    _draw_shadowed_card(
        canvas,
        panel,
        radius=24,
        fill=(*WHITE, int(255 * p_panel)),
        outline=(*BORDER_LIGHT, int(255 * p_panel)),
        outline_width=2,
        shadow_alpha=0.07 * p_panel,
        shadow_offset_y=10,
        shadow_blur=16,
    )
    draw = ImageDraw.Draw(canvas)

    # Clean horizontal gridlines
    chart_left, chart_right = 150, WIDTH - 150
    base_line = 486
    chart_h = 165
    for g in range(5):
        gy = int(base_line - (chart_h * g / 4.0))
        draw.line((chart_left, gy, chart_right, gy), fill=(*BORDER_SUBTLE, 255) if g > 0 else (*BORDER_LIGHT, 255), width=2 if g == 0 else 1)

    values = [max(0.0, min(100.0, value)) / 100 for value in chart_values[:6]]
    labels = [f"Measure {index + 1}" for index in range(len(values))]
    if not values:
        _draw_concept_scene(canvas, points, local_t, progress)
        return
    bar_w = 88
    span = chart_right - chart_left
    step = span / len(values)
    top_pts: list[tuple[float, float]] = []

    for i, val in enumerate(values):
        bp = _ease_out_cubic((local_t - (0.35 + i * 0.16)) / 0.85)
        cur_val = val * bp
        cx = chart_left + step * (i + 0.5)
        x0, x1 = int(cx - bar_w / 2), int(cx + bar_w / 2)
        top = int(base_line - chart_h * cur_val)
        col = ACCENT_TEAL if i == len(values) - 1 else (ACCENT_BLUE if i % 2 == 0 else ACCENT_INDIGO)
        if base_line - top > 4:
            # Top-rounded bar with crisp flat baseline sit
            draw.rounded_rectangle((x0, top, x1, base_line), radius=10, fill=_rgba(col, 0.92))
            if base_line - top > 12:
                draw.rectangle((x0, base_line - 10, x1, base_line), fill=_rgba(col, 0.92))
        pct = int(round(cur_val * 100))
        if bp > 0.15:
            draw.text((cx, top - 16), f"{pct}%", font=_font(15, True), fill=_rgba(INK_TITLE, bp), anchor="mm")
        draw.text((cx, base_line + 20), labels[i], font=_font(13, True), fill=_rgba(INK_MUTED, 0.9), anchor="mm")
        top_pts.append((cx, top - 34))

    # Crisp amber trendline connecting peak labels with node dots once bars grow
    tp = _ease_out_cubic((local_t - 1.35) / 0.9)
    if tp > 0.05 and len(top_pts) >= 2:
        max_seg = (len(top_pts) - 1) * tp
        whole = int(max_seg)
        frac = max_seg - whole
        pts = list(top_pts[: whole + 1])
        if whole < len(top_pts) - 1:
            ax, ay = top_pts[whole]
            bx, by = top_pts[whole + 1]
            pts.append((ax + (bx - ax) * frac, ay + (by - ay) * frac))
        if len(pts) >= 2:
            draw.line(pts, fill=_rgba(ACCENT_AMBER, 0.9), width=3)
            for dx, dy in top_pts[: whole + 1]:
                draw.ellipse((dx - 5, dy - 5, dx + 5, dy + 5), fill=(*WHITE, 255), outline=_rgba(ACCENT_AMBER, 1.0), width=2)


def _draw_concept_scene(
    canvas: Image.Image,
    points: Sequence[str],
    local_t: float,
    progress: float,
) -> None:
    cards = 3
    left, gap = 72, 34
    card_w = (WIDTH - left * 2 - gap * (cards - 1)) // cards
    base_y = 286
    card_h = 220
    icons = ("layers", "bolt", "target")
    active_idx = min(cards - 1, int(progress * cards))

    for i in range(cards):
        accent, soft, ring = PALETTE_CYCLE[i % len(PALETTE_CYCLE)]
        enter = _ease_out_cubic((local_t - (0.3 + i * 0.35)) / 0.72)
        if enter <= 0.01:
            continue
        is_active = i == active_idx and local_t > 1.6
        lift = 10 if is_active else 0
        x = left + i * (card_w + gap)
        y = int(base_y + (1.0 - enter) * 28 - lift)

        _draw_shadowed_card(
            canvas,
            (x, y, x + card_w, y + card_h),
            radius=22,
            fill=(*WHITE, int(255 * enter)),
            outline=(*accent, 210) if is_active else (*BORDER_LIGHT, int(255 * enter)),
            outline_width=3 if is_active else 2,
            shadow_alpha=(0.14 if is_active else 0.07) * enter,
            shadow_offset_y=14 if is_active else 9,
            shadow_blur=18 if is_active else 12,
        )
        draw = ImageDraw.Draw(canvas)
        # Top colored accent bar
        draw.rounded_rectangle((x + 24, y + 20, x + 84, y + 26), radius=3, fill=_rgba(accent, enter))
        # Icon chip
        chip = (x + 24, y + 46, x + 70, y + 92)
        draw.rounded_rectangle(chip, radius=14, fill=_rgba(soft, enter), outline=_rgba(ring, enter), width=1)
        _draw_icon(draw, icons[i], x + 47, y + 69, accent, enter)
        draw.text((x + 84, y + 69), f"KEY IDEA {i + 1}", font=_font(12, True), fill=_rgba(INK_MUTED, enter), anchor="lm")
        # Body text
        body_font = _font(18)
        for li, line in enumerate(_wrap(draw, points[i], body_font, card_w - 48)[:4]):
            draw.text((x + 24, y + 112 + li * 26), line, font=body_font, fill=_rgba(INK_BODY, enter))


def _draw_code_scene(
    canvas: Image.Image,
    code_snippet: str,
    points: Sequence[str],
    local_t: float,
    progress: float,
) -> None:
    lines = [line.rstrip() for line in (code_snippet or "").splitlines() if line.strip()][:9]
    if not lines:
        _draw_concept_scene(canvas, points, local_t, progress)
        return
    panel = (72, 268, WIDTH - 72, 540)
    p_panel = _ease_out_cubic((local_t - 0.12) / 0.55)
    _draw_shadowed_card(
        canvas,
        panel,
        radius=20,
        fill=(248, 250, 252, int(255 * p_panel)),
        outline=(*BORDER_LIGHT, int(255 * p_panel)),
        outline_width=2,
        shadow_alpha=0.07 * p_panel,
        shadow_offset_y=10,
        shadow_blur=14,
    )
    draw = ImageDraw.Draw(canvas)
    # Minimal light IDE chrome header
    draw.line((panel[0], panel[1] + 38, panel[2], panel[1] + 38), fill=_rgba(BORDER_LIGHT, p_panel), width=1)
    for di, col in enumerate(((248, 113, 113), (251, 191, 36), (52, 211, 153))):
        cx = panel[0] + 24 + di * 18
        cy = panel[1] + 19
        draw.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=_rgba(col, p_panel))
    draw.text((panel[0] + 84, panel[1] + 19), "example", font=_font(12, True), fill=_rgba(INK_MUTED, p_panel), anchor="lm")

    active_line = min(len(lines) - 1, int(progress * len(lines)))
    code_font = _font(17)
    y_start = panel[1] + 54
    row_h = 24
    for idx, line in enumerate(lines):
        y = y_start + idx * row_h
        if idx == active_line and local_t > 0.6:
            draw.rounded_rectangle((panel[0] + 10, y - 2, panel[2] - 10, y + row_h - 3), radius=6, fill=_rgba(ACCENT_BLUE_SOFT, 0.95))
            draw.rounded_rectangle((panel[0] + 10, y - 2, panel[0] + 14, y + row_h - 3), radius=2, fill=_rgba(ACCENT_BLUE, 1.0))
        draw.text((panel[0] + 28, y + 10), f"{idx + 1}", font=_font(13), fill=_rgba(INK_FAINT, p_panel), anchor="lm")
        color = ACCENT_BLUE if line.lstrip().startswith(("def ", "class ", "import ", "from ", "return ", "if ", "for ")) else (INK_MUTED if line.lstrip().startswith("#") else INK_TITLE)
        draw.text((panel[0] + 64, y + 10), line[:86], font=code_font, fill=_rgba(color, p_panel), anchor="lm")


def _draw_recap_scene(
    canvas: Image.Image,
    points: Sequence[str],
    local_t: float,
    progress: float,
) -> None:
    items = list(points[:3])
    left, top, gap = 92, 276, 18
    row_h = 74
    active_idx = min(max(0, len(items) - 1), int(progress * max(1, len(items))))
    for i, text in enumerate(items):
        enter = _ease_out_cubic((local_t - (0.2 + i * 0.3)) / 0.65)
        if enter <= 0.01:
            continue
        is_active = i == active_idx and local_t > 1.2
        y = int(top + i * (row_h + gap) + (1.0 - enter) * 18)
        _draw_shadowed_card(
            canvas,
            (left, y, WIDTH - left, y + row_h),
            radius=16,
            fill=(*WHITE, int(255 * enter)),
            outline=(*ACCENT_TEAL, 200) if is_active else (*BORDER_LIGHT, int(255 * enter)),
            outline_width=2,
            shadow_alpha=(0.11 if is_active else 0.05) * enter,
            shadow_offset_y=8,
            shadow_blur=12,
        )
        draw = ImageDraw.Draw(canvas)
        cx, cy = left + 34, y + row_h // 2
        draw.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=_rgba(ACCENT_TEAL_SOFT, enter), outline=_rgba(ACCENT_TEAL, enter), width=2)
        draw.line([(cx - 6, cy + 1), (cx - 1, cy + 6), (cx + 7, cy - 5)], fill=_rgba(ACCENT_TEAL, enter), width=3)
        body_font = _font(19, is_active)
        line = (_wrap(draw, text, body_font, WIDTH - left * 2 - 96) or [text])[0]
        draw.text((left + 68, cy), line, font=body_font, fill=_rgba(INK_TITLE if is_active else INK_BODY, enter), anchor="lm")


def extract_poster_frame(video_bytes: bytes, at_seconds: float = 1.2) -> bytes:
    """Extract a PNG poster thumbnail from rendered MP4 bytes."""
    if not video_bytes:
        raise ValueError("Video bytes are required to extract a poster frame")
    with tempfile.TemporaryDirectory(prefix="jinvexa-poster-") as temp:
        root = Path(temp)
        video_path = root / "chapter.mp4"
        poster_path = root / "poster.png"
        video_path.write_bytes(video_bytes)
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{max(0.0, at_seconds):.2f}",
                "-i", str(video_path),
                "-frames:v", "1",
                str(poster_path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return poster_path.read_bytes()


def _draw_footer_and_captions(
    canvas: Image.Image,
    caption_text: str,
    global_progress: float,
    scene_boundaries: Sequence[float],
    theme: VideoTheme | None = None,
) -> None:
    th = theme or THEMES["cobalt"]
    # Crisp white floating subtitle pill bar
    bar = (64, HEIGHT - 96, WIDTH - 64, HEIGHT - 34)
    _draw_shadowed_card(
        canvas,
        bar,
        radius=16,
        fill=(*WHITE, 248),
        outline=(*BORDER_LIGHT, 255),
        outline_width=1,
        shadow_alpha=0.06,
        shadow_offset_y=4,
        shadow_blur=10,
    )
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((bar[0] + 14, bar[1] + 15, bar[0] + 19, bar[3] - 15), radius=3, fill=(*th.accent, 255))
    if caption_text:
        cap_font = _font(18)
        lines = _wrap(draw, caption_text, cap_font, WIDTH - 200)
        display = lines[0] if lines else caption_text[:115]
        draw.text((bar[0] + 34, (bar[1] + bar[3]) // 2), display, font=cap_font, fill=(*INK_TITLE, 255), anchor="lm")

    # Smooth chapter progress rail along very bottom edge with scene ticks
    rail_y0, rail_y1 = HEIGHT - 8, HEIGHT
    draw.rectangle((0, rail_y0, WIDTH, rail_y1), fill=(*BORDER_LIGHT, 255))
    fill_w = int(WIDTH * _clamp(global_progress))
    if fill_w > 0:
        draw.rectangle((0, rail_y0, fill_w, rail_y1), fill=(*th.accent, 255))
    for b in scene_boundaries:
        tx = int(WIDTH * _clamp(b))
        if 4 < tx < WIDTH - 4:
            draw.rectangle((tx - 1, rail_y0, tx + 1, rail_y1), fill=(*WHITE, 255))


def _stamp(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def _caption_chunks(text: str, total_duration: float) -> list[tuple[float, float, str]]:
    words = text.split()
    if not words:
        return []
    chunks = [words[index:index + 12] for index in range(0, len(words), 12)]
    total = len(words)
    result: list[tuple[float, float, str]] = []
    elapsed = 0.0
    for chunk in chunks:
        start = elapsed
        elapsed += total_duration * len(chunk) / total
        result.append((start, elapsed, " ".join(chunk)))
    return result


def _write_subtitles(cues: Sequence[tuple[float, float, str]], srt_path: Path, vtt_path: Path) -> None:
    srt: list[str] = []
    vtt: list[str] = ["WEBVTT", ""]
    for index, (start, end, caption) in enumerate(cues, 1):
        srt.extend([str(index), f"{_stamp(start)} --> {_stamp(end)}", caption, ""])
        vtt.extend([f"{_stamp(start).replace(',', '.')} --> {_stamp(end).replace(',', '.')}", caption, ""])
    srt_path.write_text("\n".join(srt), encoding="utf-8")
    vtt_path.write_text("\n".join(vtt), encoding="utf-8")


def _active_caption(cues: Sequence[tuple[float, float, str]], t: float, fallback: str) -> str:
    for start, end, text in cues:
        if start <= t <= end:
            return text
    return fallback


def _caption_chunks_from_word_cues(word_cues: Sequence[object], max_duration: float) -> list[tuple[float, float, str]]:
    """Group edge-tts WordBoundary cues into 12-word subtitle phrases aligned to real speech."""
    cleaned: list[tuple[float, float, str]] = []
    for cue in word_cues:
        text = str(getattr(cue, "text", "") or "").strip()
        if not text:
            continue
        start_s = max(0.0, min(max_duration, float(getattr(cue, "start_s", 0.0))))
        end_s = max(start_s + 0.04, min(max_duration, float(getattr(cue, "end_s", start_s + 0.04))))
        cleaned.append((start_s, end_s, text))
    if not cleaned:
        return []
    result: list[tuple[float, float, str]] = []
    for index in range(0, len(cleaned), 12):
        chunk = cleaned[index:index + 12]
        result.append((chunk[0][0], chunk[-1][1], " ".join(item[2] for item in chunk)))
    return result


def _append_custom_outro_video(main_mp4: Path, outro_mp4: Path, output_mp4: Path) -> float:
    """Seamlessly normalize and append an external AI-generated outro MP4 (e.g. Veo 3) at 1080p 30fps."""
    has_outro_audio = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type",
         "-of", "csv=p=0", str(outro_mp4)],
        capture_output=True, text=True, timeout=15,
    ).stdout.strip() != ""
    outro_dur = probe_audio_duration(outro_mp4)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(main_mp4), "-i", str(outro_mp4)]
    if has_outro_audio:
        fc = (
            "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,"
            "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=white,fps=30,setsar=1,format=yuv420p[v0];"
            "[1:v]scale=1920:1080:force_original_aspect_ratio=decrease,"
            "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=white,fps=30,setsar=1,format=yuv420p[v1];"
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0];"
            "[1:a]aformat=sample_rates=48000:channel_layouts=stereo[a1];"
            "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
        )
    else:
        fc = (
            "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,"
            "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=white,fps=30,setsar=1,format=yuv420p[v0];"
            "[1:v]scale=1920:1080:force_original_aspect_ratio=decrease,"
            "pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=white,fps=30,setsar=1,format=yuv420p[v1];"
            "[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0];"
            f"anullsrc=r=48000:cl=stereo[asil];[asil]atrim=0:{outro_dur:.3f},asetpts=PTS-STARTPTS[a1];"
            "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
        )
    cmd.extend([
        "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p", "-g", "60",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
        str(output_mp4),
    ])
    subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180)
    return probe_audio_duration(output_mp4)


def _draw_marketing_outro(
    canvas: Image.Image,
    local_t: float,
    outro_dur: float,
    theme: VideoTheme,
    marketing_url: str,
) -> None:
    """Render a crisp 5-second white/light-theme YouTube CTA card (Like, Share, Subscribe + Jinvexa URL)."""
    draw = ImageDraw.Draw(canvas)
    # Eyebrow
    enter = _ease_out_cubic(min(1.0, local_t / 0.45))
    y_shift = int((1.0 - enter) * 18)
    draw.text(
        (WIDTH // 2, 148 + y_shift),
        "CONTINUE LEARNING WITH JINVEXA",
        font=_font(16, True),
        fill=_rgba(theme.accent, enter),
        anchor="mm",
    )
    # Main Headline
    draw.text(
        (WIDTH // 2, 212 + y_shift),
        "Like, Share & Subscribe",
        font=_font(52, True),
        fill=_rgba(INK_TITLE, enter),
        anchor="mm",
    )
    draw.text(
        (WIDTH // 2, 268 + y_shift),
        "Don’t miss the next daily lesson in this series.",
        font=_font(22, False),
        fill=_rgba(INK_MUTED, enter),
        anchor="mm",
    )

    # 3 staggered action pills: Like, Share, Subscribe
    pills = [
        ("LIKE", "Save helpful lessons"),
        ("SHARE", "Help peers learn too"),
        ("SUBSCRIBE", "Get daily episodes"),
    ]
    pill_w, pill_h, gap = 250, 92, 28
    total_w = len(pills) * pill_w + (len(pills) - 1) * gap
    start_x = (WIDTH - total_w) // 2
    for idx, (label, sub) in enumerate(pills):
        p_t = _ease_out_back(min(1.0, max(0.0, (local_t - 0.18 - idx * 0.14) / 0.50)), overshoot=1.2)
        p_alpha = _clamp((local_t - 0.18 - idx * 0.14) / 0.35)
        if p_alpha <= 0.01:
            continue
        x0 = start_x + idx * (pill_w + gap)
        y0 = 326 + int((1.0 - p_t) * 20)
        is_sub = idx == 2
        _draw_shadowed_card(
            canvas,
            (x0, y0, x0 + pill_w, y0 + pill_h),
            radius=18,
            fill=_rgba(theme.accent if is_sub else WHITE, p_alpha),
            outline=_rgba(theme.accent if is_sub else theme.accent_ring, p_alpha),
            outline_width=2,
            shadow_alpha=0.10 * p_alpha,
            shadow_offset_y=8,
            shadow_blur=14,
        )
        d = ImageDraw.Draw(canvas)
        d.text(
            (x0 + pill_w // 2, y0 + 34),
            label,
            font=_font(21, True),
            fill=_rgba(WHITE if is_sub else theme.accent, p_alpha),
            anchor="mm",
        )
        d.text(
            (x0 + pill_w // 2, y0 + 64),
            sub,
            font=_font(14, False),
            fill=_rgba(WHITE if is_sub else INK_MUTED, 0.92 * p_alpha if is_sub else p_alpha),
            anchor="mm",
        )

    # Highlighted Visit Jinvexa URL card
    cta_a = _clamp((local_t - 0.45) / 0.45)
    if cta_a > 0.01:
        cy0 = 472 + int((1.0 - _ease_out_cubic(cta_a)) * 18)
        card_box = (170, cy0, WIDTH - 170, cy0 + 136)
        _draw_shadowed_card(
            canvas,
            card_box,
            radius=22,
            fill=_rgba(WHITE, cta_a),
            outline=_rgba(theme.accent, 0.35 * cta_a),
            outline_width=2,
            shadow_alpha=0.10 * cta_a,
            shadow_offset_y=10,
            shadow_blur=18,
        )
        d = ImageDraw.Draw(canvas)
        d.text(
            (WIDTH // 2, cy0 + 42),
            "Visit Jinvexa for personalised and professional courses & studies",
            font=_font(21, True),
            fill=_rgba(INK_TITLE, cta_a),
            anchor="mm",
        )
        url_display = (marketing_url or DEFAULT_MARKETING_URL).strip()
        u_box = (WIDTH // 2 - 280, cy0 + 68, WIDTH // 2 + 280, cy0 + 114)
        d.rounded_rectangle(u_box, radius=14, fill=_rgba(theme.accent_soft, cta_a), outline=_rgba(theme.accent_ring, cta_a), width=2)
        d.text(
            (WIDTH // 2, cy0 + 91),
            url_display[:56],
            font=_font(20, True),
            fill=_rgba(theme.accent, cta_a),
            anchor="mm",
        )

    # Bottom progress rail full at 100%
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, HEIGHT - 8, WIDTH, HEIGHT), fill=(*theme.accent, 255))


def render_chapter_video(
    lesson_text: str,
    course_title: str,
    chapter_title: str,
    audio_bytes: bytes,
    narration_duration_seconds: float | None = None,
    word_cues: Sequence[object] | None = None,
    scene_durations: Sequence[float] | None = None,
    enforce_min_duration: bool = True,
    theme: str | None = None,
    resolution: str = "1080p",
    append_marketing_outro: bool = False,
    outro_seconds: float = 5.0,
    marketing_url: str | None = None,
) -> tuple[bytes, bytes, float]:
    """Render a white/light-theme animated 1080p (or 720p) H.264 MP4 with AAC narration and captions."""
    if not audio_bytes:
        raise ValueError("Narration audio is required to render a chapter video")

    video_theme = select_theme(course_title, chapter_title, theme_name=theme)
    scenes = plan_scenes(lesson_text, chapter_title)
    use_external_outro = bool(append_marketing_outro and DEFAULT_OUTRO_VIDEO_PATH.exists())
    outro_dur = max(0.0, float(outro_seconds)) if (append_marketing_outro and not use_external_outro) else 0.0
    resolved_url = (marketing_url or DEFAULT_MARKETING_URL).strip()
    with tempfile.TemporaryDirectory(prefix="jinvexa-video-") as temp:
        root = Path(temp)
        raw_audio_path = root / "narration_raw.mp3"
        raw_audio_path.write_bytes(audio_bytes)
        base_audio_duration = probe_audio_duration(raw_audio_path)

        # If appending a marketing outro, cleanly pad narration audio with exact outro silence
        # so the audio stream and video stream stay 100% frame-locked to the final millisecond.
        if outro_dur > 0.0:
            audio_path = root / "narration.mp3"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(raw_audio_path),
                    "-af", f"apad=pad_dur={outro_dur:.3f}",
                    "-t", f"{base_audio_duration + outro_dur:.3f}",
                    "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "96k",
                    str(audio_path),
                ],
                check=True, capture_output=True, text=True, timeout=60,
            )
            audio_duration = probe_audio_duration(audio_path)
            content_duration = base_audio_duration
        else:
            audio_path = raw_audio_path
            audio_duration = base_audio_duration
            content_duration = (
                max(MIN_VIDEO_DURATION_SECONDS, audio_duration)
                if enforce_min_duration and audio_duration + 0.25 < MIN_VIDEO_DURATION_SECONDS
                else audio_duration
            )

        video_duration = content_duration + outro_dur
        caption_duration = min(narration_duration_seconds or base_audio_duration, content_duration)

        plain_script = _plain_text(lesson_text)[:5000]
        cues = (
            _caption_chunks_from_word_cues(word_cues, caption_duration)
            if word_cues
            else []
        )
        if not cues:
            cues = _caption_chunks(plain_script, caption_duration)
        srt_path, vtt_path = root / "captions.srt", root / "captions.vtt"
        _write_subtitles(cues, srt_path, vtt_path)

        # Compute scene timeline: exact per-scene durations when provided, else word-count proportional.
        timeline: list[tuple[float, float, Scene, list[str]]] = []
        cursor = 0.0
        boundaries: list[float] = []
        if scene_durations and len(scene_durations) == len(scenes):
            total_sd = max(0.01, sum(max(0.1, float(d)) for d in scene_durations))
            scale = content_duration / total_sd
            for scene, raw_d in zip(scenes, scene_durations):
                dur = max(0.1, float(raw_d)) * scale
                timeline.append((cursor, cursor + dur, scene, _extract_points(scene, 3)))
                cursor += dur
                if cursor < content_duration - 0.1:
                    boundaries.append(cursor / max(0.01, video_duration))
        else:
            total_words = max(1, sum(len(scene.narration.split()) for scene in scenes))
            for scene in scenes:
                dur = content_duration * max(1, len(scene.narration.split())) / total_words
                timeline.append((cursor, cursor + dur, scene, _extract_points(scene, 3)))
                cursor += dur
                if cursor < content_duration - 0.1:
                    boundaries.append(cursor / max(0.01, video_duration))

        base_canvas = _build_base_canvas(video_theme)
        silent_video = root / "silent.mp4"
        output_path = root / "chapter.mp4"

        use_1080p = str(resolution or "1080p").lower() != "720p"
        vf_args = (
            ["-vf", f"scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:flags=lanczos,unsharp=3:3:0.3:3:3:0.0"]
            if use_1080p
            else []
        )
        ffmpeg_cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo",
            "-s", f"{WIDTH}x{HEIGHT}", "-pix_fmt", "rgb24",
            "-r", str(RENDER_FPS), "-i", "-",
            *vf_args,
            "-c:v", "libx264", "-threads", "4", "-preset", "veryfast", "-crf", "20",
            "-profile:v", "high", "-level", "4.1",
            "-pix_fmt", "yuv420p", "-g", str(FPS * 2),
            str(silent_video),
        ]
        total_frames = max(1, int(round(video_duration * RENDER_FPS)))
        proc = subprocess.Popen(
            ffmpeg_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            preexec_fn=(lambda: os.nice(10)) if hasattr(os, "nice") else None,
        )
        assert proc.stdin is not None
        try:
            def _render_scene_frame(idx: int, t_val: float, local_t_val: float, prog_val: float, caption_val: str, speaking_val: bool) -> Image.Image:
                _, _, sc, pts = timeline[idx]
                img = base_canvas.copy()
                _draw_header(img, course_title, idx, len(timeline), global_t=t_val, speaking=speaking_val, theme=video_theme)
                _draw_title_block(img, sc, local_t_val)
                if sc.visual_type == "flow":
                    _draw_flow_scene(img, pts, local_t_val, prog_val)
                elif sc.visual_type == "network":
                    _draw_network_scene(img, pts, local_t_val, prog_val)
                elif sc.visual_type == "compare":
                    _draw_compare_scene(img, pts, local_t_val, prog_val)
                elif sc.visual_type == "chart":
                    _draw_chart_scene(img, pts, local_t_val, prog_val, sc.chart_values)
                elif sc.visual_type == "code":
                    _draw_code_scene(img, sc.code_snippet, pts, local_t_val, prog_val)
                elif sc.visual_type == "recap":
                    _draw_recap_scene(img, pts, local_t_val, prog_val)
                else:
                    _draw_concept_scene(img, pts, local_t_val, prog_val)
                _draw_footer_and_captions(img, caption_val, t_val / max(0.01, video_duration), boundaries, theme=video_theme)
                return img

            scene_cursor = 0
            crossfade_s = 0.35
            for frame_idx in range(total_frames):
                t = frame_idx / float(RENDER_FPS)
                if outro_dur > 0.0 and t >= content_duration:
                    outro_local_t = t - content_duration
                    outro_frame = base_canvas.copy()
                    _draw_marketing_outro(outro_frame, outro_local_t, outro_dur, video_theme, resolved_url)
                    if outro_local_t < crossfade_s and timeline:
                        prev_start, prev_end, prev_sc, prev_pts = timeline[-1]
                        prev_local = max(0.0, prev_end - prev_start)
                        prev_cap = prev_pts[0] if prev_pts else prev_sc.title
                        prev_frame = _render_scene_frame(len(timeline) - 1, content_duration, prev_local, 1.0, prev_cap, False)
                        alpha = _ease_out_cubic(outro_local_t / crossfade_s)
                        outro_frame = Image.blend(prev_frame, outro_frame, alpha)
                    proc.stdin.write(outro_frame.convert("RGB").tobytes())
                    continue

                while scene_cursor < len(timeline) - 1 and t >= timeline[scene_cursor][1]:
                    scene_cursor += 1
                start_t, end_t, scene, points = timeline[scene_cursor]
                scene_dur = max(0.01, end_t - start_t)
                local_t = max(0.0, t - start_t)
                progress = _clamp(local_t / scene_dur)
                speaking = t <= caption_duration
                fallback_caption = points[0] if points else scene.title
                caption = _active_caption(cues, t, fallback_caption) if speaking else scene.title

                frame = _render_scene_frame(scene_cursor, t, local_t, progress, caption, speaking)

                # Smooth cross-fade transition during the first 0.35s of a new scene.
                if scene_cursor > 0 and local_t < crossfade_s:
                    prev_start, prev_end, _, _ = timeline[scene_cursor - 1]
                    prev_local = max(0.0, prev_end - prev_start)
                    prev_frame = _render_scene_frame(scene_cursor - 1, t, prev_local, 1.0, caption, speaking)
                    alpha = _ease_out_cubic(local_t / crossfade_s)
                    frame = Image.blend(prev_frame, frame, alpha)

                proc.stdin.write(frame.convert("RGB").tobytes())
            proc.stdin.close()
            stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            rc = proc.wait(timeout=max(240, int(video_duration * 8)))
            if rc != 0:
                raise RuntimeError(f"FFmpeg rawvideo encode failed ({rc}): {stderr_out}")
        except Exception:
            if proc.poll() is None:
                proc.kill()
            raise

        # Mux video + narration AAC + embedded mov_text captions with strict A/V timestamp lock
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(silent_video), "-i", str(audio_path), "-i", str(srt_path),
                "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0",
                "-c:v", "copy",
                "-af", "aresample=async=1:first_pts=0",
                "-c:a", "aac", "-b:a", "128k",
                "-c:s", "mov_text", "-movflags", "+faststart",
                str(output_path),
            ],
            check=True, capture_output=True, text=True,
            timeout=max(180, int(video_duration * 6)),
        )
        if use_external_outro:
            final_with_outro = root / "chapter_with_outro.mp4"
            final_dur = _append_custom_outro_video(output_path, DEFAULT_OUTRO_VIDEO_PATH, final_with_outro)
            return final_with_outro.read_bytes(), vtt_path.read_bytes(), final_dur
        return output_path.read_bytes(), vtt_path.read_bytes(), video_duration
