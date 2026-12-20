import asyncio
import os
import re
import edge_tts


def markdown_to_speech(text: str) -> str:
    """Convert raw Markdown into natural, pause-aware spoken prose for TTS.

    Strips `#` / `##` / `###` markers, emphasis tokens, code fences, table pipes,
    links, images, and HTML tags while turning headings, list items, and table rows
    into clean spoken sentences separated by natural pauses.
    """
    if not text:
        return ""

    # Normalize newlines
    out = text.replace("\r\n", "\n").replace("\r", "\n")

    # Remove fenced code blocks completely so TTS never reads syntax
    out = re.sub(r"```[\s\S]*?```", "\n\n", out)

    # Convert inline images ![alt](url) -> alt text (or drop if empty)
    out = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", out)

    # Convert Markdown links [label](url) -> label
    out = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", out)

    # Remove raw HTML tags
    out = re.sub(r"<[^>]+>", " ", out)

    processed_lines: list[str] = []
    for raw_line in out.split("\n"):
        line = raw_line.strip()
        if not line:
            processed_lines.append("")
            continue

        # Drop horizontal rules (---, ***, ___)
        if re.match(r"^([-*_])\1{2,}\s*$", line):
            processed_lines.append("")
            continue

        # Drop Markdown table separator rows (|---|---|)
        if re.match(r"^\|?[\s:|-]*-{2,}[\s:|-]*\|?$", line) and set(line) <= set("|-: "):
            continue

        # Convert Markdown table rows into readable clauses
        if line.startswith("|") and line.endswith("|") and line.count("|") >= 2:
            cells = [c.strip() for c in line.strip("|").split("|") if c.strip()]
            if cells:
                row_text = ", ".join(cells)
                if row_text[-1] not in ".!?:":
                    row_text += "."
                processed_lines.append(row_text)
            continue

        # Headings: strip `#` markers and add a clear spoken pause
        h_match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
        if h_match:
            heading = h_match.group(1).strip()
            if heading and heading[-1] not in ".!?:":
                heading += "."
            processed_lines.append("")
            processed_lines.append(heading)
            processed_lines.append("")
            continue

        # Blockquotes
        line = re.sub(r"^>+\s*", "", line)

        # Bullet / numbered list items -> clean sentence pause
        list_match = re.match(r"^(?:[-*+]|\d+[.)])\s+(.+)$", line)
        if list_match:
            item = list_match.group(1).strip()
            if item and item[-1] not in ".!?;:":
                item += "."
            processed_lines.append(item)
            continue

        processed_lines.append(line)

    out = "\n".join(processed_lines)

    # Strip inline Markdown emphasis / code / strike markers
    out = re.sub(r"`([^`]+)`", r"\1", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"\1", out)
    out = re.sub(r"__([^_]+)__", r"\1", out)
    out = re.sub(r"\*([^*]+)\*", r"\1", out)
    out = re.sub(r"~~([^~]+)~~", r"\1", out)
    # Remove any stray Markdown control characters (#, *, `, |, ~)
    out = re.sub(r"[#*`|~]+", " ", out)
    # Preserve single underscores inside identifiers only if word-internal; otherwise remove
    out = re.sub(r"(?<!\w)_+|_+(?!\w)", "", out)

    # Collapse excessive spaces while preserving paragraph pauses
    out = re.sub(r"[ \t]+", " ", out)
    out = re.sub(r" *\n *", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)

    # Encourage natural sentence pauses
    out = out.replace(". ", ".\n")
    out = out.replace("? ", "?\n")
    out = out.replace("! ", "!\n")
    out = re.sub(r"\n{3,}", "\n\n", out)

    return out.strip()


class TextToSpeech:
    def __init__(self):
        self.voices = {
            "male": "en-US-AndrewMultilingualNeural",
            "female": "en-US-AvaMultilingualNeural",
        }

    async def _generate(self, text, voice, output):
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice,
            rate="-5%",      # Slightly slower for teaching
            pitch="+2Hz",    # Slightly brighter
            volume="+5%",
        )
        await communicate.save(output)

    def _prepare_text(self, text: str) -> str:
        return markdown_to_speech(text)

    def speak(self, txt, gender="female", output="speech.mp3"):
        gender = gender.lower()
        if gender not in self.voices:
            raise ValueError("Gender must be either 'male' or 'female'.")

        txt = self._prepare_text(txt)
        try:
            asyncio.run(self._generate(txt, self.voices[gender], output))
        except RuntimeError:
            loop = asyncio.get_event_loop()
            loop.run_until_complete(self._generate(txt, self.voices[gender], output))

        return os.path.abspath(output)

    async def speak_async(self, txt, gender="female", output="speech.mp3"):
        """Async version of speak - safe to call from within an event loop."""
        gender = gender.lower()
        if gender not in self.voices:
            raise ValueError("Gender must be either 'male' or 'female'.")

        txt = self._prepare_text(txt)
        await self._generate(txt, self.voices[gender], output)
        return os.path.abspath(output)
