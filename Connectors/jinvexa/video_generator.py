"""Template-driven narrated chapter video renderer.

The renderer never executes model-authored code. It extracts lesson sections,
chooses a small visual template for each scene, and lets the supplied narration
audio determine scene and caption timing.
"""

from __future__ import annotations

import math
import re
import subprocess
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont


WIDTH = 1280
HEIGHT = 720
FPS = 24
MIN_AUDIO_DURATION_SECONDS = 150.0
MIN_VIDEO_DURATION_SECONDS = 180.0


def probe_audio_duration(audio_path: Path) -> float:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    duration = float(probe.stdout.strip())
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Narration audio duration could not be determined")
    return duration


def ensure_minimum_audio_duration(audio_bytes: bytes) -> tuple[bytes, float, float]:
    """Pad narration with trailing silence when needed; return bytes, original and final durations."""
    if not audio_bytes:
        raise ValueError("Narration audio is required")
    with tempfile.TemporaryDirectory(prefix="jinvexa-audio-floor-") as temp:
        root = Path(temp)
        source = root / "source-audio"
        padded = root / "narration.mp3"
        source.write_bytes(audio_bytes)
        original_duration = probe_audio_duration(source)
        if original_duration >= MIN_AUDIO_DURATION_SECONDS:
            return audio_bytes, original_duration, original_duration
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
             "-af", f"apad=whole_dur={MIN_AUDIO_DURATION_SECONDS}", "-t", str(MIN_AUDIO_DURATION_SECONDS),
             "-vn", "-codec:a", "libmp3lame", "-b:a", "96k", str(padded)],
            check=True, capture_output=True, text=True, timeout=120,
        )
        final_duration = probe_audio_duration(padded)
        if final_duration + 0.25 < MIN_AUDIO_DURATION_SECONDS:
            raise RuntimeError(f"Audio duration floor failed: {final_duration:.2f}s")
        return padded.read_bytes(), original_duration, final_duration


@dataclass(frozen=True)
class Scene:
    title: str
    narration: str
    visual_type: str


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
                sections.append((heading, " ".join(body)))
                body = []
            heading = _plain_text(match.group(1))[:90] or heading
        elif line.strip():
            body.append(line.strip())
    if body:
        sections.append((heading, " ".join(body)))
    if not sections:
        sections = [(chapter_title or "Chapter", lesson_text or "")]

    raw: list[Scene] = []
    for section_title, section_text in sections:
        sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", _plain_text(section_text)) if part.strip()]
        groups = [sentences[i:i + 3] for i in range(0, len(sentences), 3)] or [[section_text.strip()]]
        for group_index, group in enumerate(groups):
            narration = " ".join(group).strip()
            if not narration:
                continue
            title = section_title if group_index == 0 else (group[0][:70].rsplit(" ", 1)[0] if len(group[0]) > 70 else group[0])
            lowered = narration.lower()
            if any(word in lowered for word in ("step", "process", "first", "then", "sequence", "workflow")):
                visual = "flow"
            elif any(word in lowered for word in ("network", "neuron", "layer", "connect", "architecture")):
                visual = "network"
            elif any(word in lowered for word in ("compare", "versus", "difference", "whereas", "while")):
                visual = "compare"
            elif any(word in lowered for word in ("data", "chart", "metric", "increase", "decrease", "percentage")):
                visual = "chart"
            else:
                visual = "concept"
            raw.append(Scene(title[:90], narration, visual))

    if len(raw) <= max_scenes:
        return raw or [Scene(chapter_title or "Chapter", _plain_text(lesson_text) or "Lesson overview", "concept")]
    # Merge adjacent scenes proportionally so all narration remains represented.
    merged: list[Scene] = []
    for index in range(max_scenes):
        start = round(index * len(raw) / max_scenes)
        end = round((index + 1) * len(raw) / max_scenes)
        chunk = raw[start:max(end, start + 1)]
        merged.append(Scene(chunk[0].title, " ".join(scene.narration for scene in chunk), chunk[0].visual_type))
    return merged


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path in paths:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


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


def _draw_scene(scene: Scene, course_title: str, output: Path, index: int, total: int) -> None:
    image = Image.new("RGB", (WIDTH, HEIGHT), "#081426")
    draw = ImageDraw.Draw(image)
    # Soft vertical colour field and a restrained accent rail.
    for y in range(HEIGHT):
        blend = y / HEIGHT
        colour = (8, int(20 + 13 * blend), int(38 + 24 * blend))
        draw.line((0, y, WIDTH, y), fill=colour)
    draw.rounded_rectangle((48, 48, 58, HEIGHT - 48), radius=5, fill="#4f8cff")
    label_font, title_font, body_font = _font(18, True), _font(44, True), _font(23)
    draw.text((88, 52), (course_title or "Jinvexa learning").upper()[:70], font=label_font, fill="#9db9e8")
    draw.text((1120, 52), f"{index + 1:02d} / {total:02d}", font=label_font, fill="#9db9e8", anchor="ra")
    title_lines = _wrap(draw, scene.title, title_font, 1080)[:2]
    y = 120
    for line in title_lines:
        draw.text((88, y), line, font=title_font, fill="#f7f9fd")
        y += 56

    summary = [s.strip() for s in re.split(r"(?<=[.!?])\s+", scene.narration) if s.strip()][:3]
    if scene.visual_type == "network":
        points = [(250, 405), (400, 355), (400, 455), (580, 330), (580, 405), (580, 480), (800, 405), (1010, 405)]
        links = [(0, 1), (0, 2), (1, 3), (1, 4), (2, 4), (2, 5), (3, 6), (4, 6), (5, 6), (6, 7)]
        for a, b in links:
            draw.line((*points[a], *points[b]), fill="#42698f", width=3)
        for point_index, (x, py) in enumerate(points):
            color = "#76a9ff" if point_index in (0, 7) else "#54d6b1"
            draw.ellipse((x - 19, py - 19, x + 19, py + 19), fill=color, outline="#d8e8ff", width=2)
        for position, label in zip((250, 490, 760, 1010), ("INPUT", "PROCESS", "HIDDEN", "OUTPUT")):
            draw.text((position, 530), label, font=_font(15, True), fill="#a8bdd9", anchor="mm")
    elif scene.visual_type in ("flow", "compare"):
        cards = 2 if scene.visual_type == "compare" else 3
        left, gap = 105, 36
        card_width = (WIDTH - 210 - gap * (cards - 1)) // cards
        for card_index in range(cards):
            x = left + card_index * (card_width + gap)
            draw.rounded_rectangle((x, 330, x + card_width, 495), radius=22, fill="#122b49", outline="#315579", width=2)
            value = summary[min(card_index, len(summary) - 1)] if summary else scene.title
            text_lines = _wrap(draw, value[:110], body_font, card_width - 38)[:3]
            ty = 360
            for line in text_lines:
                draw.text((x + 20, ty), line, font=_font(17), fill="#e4edfa")
                ty += 30
            draw.ellipse((x + 18, 302, x + 52, 336), fill="#4f8cff")
            draw.text((x + 35, 319), str(card_index + 1), font=_font(16, True), fill="white", anchor="mm")
            if card_index < cards - 1 and scene.visual_type == "flow":
                mid_y = 412
                draw.line((x + card_width + 3, mid_y, x + card_width + gap - 7, mid_y), fill="#69a3ff", width=4)
                draw.polygon([(x + card_width + gap - 7, mid_y), (x + card_width + gap - 20, mid_y - 9), (x + card_width + gap - 20, mid_y + 9)], fill="#69a3ff")
    elif scene.visual_type == "chart":
        values = [0.38, 0.56, 0.48, 0.78, 0.92]
        for i, value in enumerate(values):
            x = 300 + i * 140
            top = int(490 - value * 190)
            draw.rounded_rectangle((x, top, x + 74, 490), radius=12, fill="#4f8cff" if i < 4 else "#54d6b1")
            draw.line((x + 37, 510, x + 37, 525), fill="#7892b3", width=2)
        draw.line((255, 490, 1030, 490), fill="#7892b3", width=2)
    else:
        # Concept cards pair short takeaways with a gentle visual hierarchy.
        for card_index, sentence in enumerate(summary[:3]):
            x = 105 + card_index * 360
            draw.rounded_rectangle((x, 333, x + 320, 490), radius=22, fill="#122b49", outline="#315579", width=2)
            draw.rounded_rectangle((x + 22, 355, x + 56, 389), radius=10, fill=("#4f8cff", "#54d6b1", "#c58bff")[card_index])
            for line_index, line in enumerate(_wrap(draw, sentence[:110], _font(17), 270)[:3]):
                draw.text((x + 22, 410 + line_index * 26), line, font=_font(17), fill="#e4edfa")

    draw.rounded_rectangle((88, 598, 1192, 650), radius=16, fill="#10243d", outline="#234261")
    hint = summary[0] if summary else "A visual explanation of the chapter’s key idea."
    draw.text((112, 612), _wrap(draw, hint, _font(16), 1040)[0][:130], font=_font(16), fill="#b8cbe4")
    image.save(output, format="PNG", optimize=True)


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
    position = 0
    elapsed = 0.0
    for chunk in chunks:
        start = elapsed
        elapsed += total_duration * len(chunk) / total
        result.append((start, elapsed, " ".join(chunk)))
        position += len(chunk)
    return result


def _write_subtitles(text: str, duration: float, srt_path: Path, vtt_path: Path) -> None:
    cues = _caption_chunks(text, duration)
    srt: list[str] = []
    vtt: list[str] = ["WEBVTT", ""]
    for index, (start, end, caption) in enumerate(cues, 1):
        srt.extend([str(index), f"{_stamp(start)} --> {_stamp(end)}", caption, ""])
        vtt.extend([f"{_stamp(start).replace(',', '.')} --> {_stamp(end).replace(',', '.')}", caption, ""])
    srt_path.write_text("\n".join(srt), encoding="utf-8")
    vtt_path.write_text("\n".join(vtt), encoding="utf-8")


def render_chapter_video(
    lesson_text: str,
    course_title: str,
    chapter_title: str,
    audio_bytes: bytes,
    narration_duration_seconds: float | None = None,
) -> tuple[bytes, bytes, float]:
    """Render an H.264 MP4 with AAC narration, embedded captions, and sidecar VTT."""
    if not audio_bytes:
        raise ValueError("Narration audio is required to render a chapter video")
    scenes = plan_scenes(lesson_text, chapter_title)
    with tempfile.TemporaryDirectory(prefix="jinvexa-video-") as temp:
        root = Path(temp)
        audio_path = root / "narration.mp3"
        audio_path.write_bytes(audio_bytes)
        audio_duration = probe_audio_duration(audio_path)
        video_duration = max(MIN_VIDEO_DURATION_SECONDS, audio_duration)
        caption_duration = min(narration_duration_seconds or audio_duration, audio_duration)

        total_words = max(1, sum(len(scene.narration.split()) for scene in scenes))
        segment_paths: list[Path] = []
        for index, scene in enumerate(scenes):
            segment = root / f"scene-{index:02d}.mp4"
            poster = root / f"scene-{index:02d}.png"
            _draw_scene(scene, course_title, poster, index, len(scenes))
            scene_duration = video_duration * max(1, len(scene.narration.split())) / total_words
            frames = max(24, int(round(scene_duration * FPS)))
            fade_out_start = max(0.0, scene_duration - 0.22)
            vf = (
                f"zoompan=z='min(zoom+0.00025,1.035)':d=1:s={WIDTH}x{HEIGHT}:fps={FPS},"
                f"fade=t=in:st=0:d=0.22,fade=t=out:st={fade_out_start:.3f}:d=0.22,format=yuv420p"
            )
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(poster), "-vf", vf, "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", "-pix_fmt", "yuv420p", str(segment)],
                check=True, capture_output=True, text=True, timeout=max(90, int(scene_duration * 10)),
            )
            segment_paths.append(segment)

        concat_path = root / "scenes.txt"
        concat_path.write_text("\n".join(f"file '{path.as_posix()}'" for path in segment_paths), encoding="utf-8")
        silent_video = root / "silent.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_path), "-c", "copy", str(silent_video)],
            check=True, capture_output=True, text=True, timeout=90,
        )
        plain_script = _plain_text(lesson_text)[:5000]
        srt_path, vtt_path, output_path = root / "captions.srt", root / "captions.vtt", root / "chapter.mp4"
        _write_subtitles(plain_script, caption_duration, srt_path, vtt_path)
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(silent_video), "-i", str(audio_path), "-i", str(srt_path), "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-c:s", "mov_text", "-movflags", "+faststart", str(output_path)],
            check=True, capture_output=True, text=True, timeout=max(180, int(video_duration * 12)),
        )
        return output_path.read_bytes(), vtt_path.read_bytes(), video_duration

