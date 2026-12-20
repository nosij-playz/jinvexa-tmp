import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from Connectors.jinvexa.video_generator import plan_scenes, render_chapter_video


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools are required")
class VideoGeneratorTests(unittest.TestCase):
    def test_scene_plan_is_bounded_and_keeps_the_lesson(self):
        script = "# Intro\n\n" + " ".join(
            f"## Section {index}\nThe process has step {index}. It connects a concept to an example."
            for index in range(14)
        )
        scenes = plan_scenes(script, "A course chapter")
        self.assertLessEqual(len(scenes), 7)
        self.assertTrue(all(scene.narration for scene in scenes))
        self.assertIn("step 13", " ".join(scene.narration for scene in scenes))

    def test_render_outputs_h264_aac_and_caption_files(self):
        with tempfile.TemporaryDirectory(prefix="jinvexa-video-test-") as temp:
            audio_path = Path(temp) / "test.mp3"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=24000",
                    "-t", "2.8", "-codec:a", "libmp3lame", "-b:a", "48k", str(audio_path),
                ],
                check=True,
                capture_output=True,
                timeout=30,
            )
            mp4, vtt, duration = render_chapter_video(
                "# Introduction\nLearning is a sequence of ideas.\n\n## Example\nA visual explanation makes the process easier to understand.",
                "Video systems",
                "How the process works",
                audio_path.read_bytes(),
            )
            self.assertGreater(len(mp4), 10_000)
            self.assertIn(b"WEBVTT", vtt)
            self.assertIn(b"visual explanation", vtt)
            self.assertGreater(duration, 2)

            result = subprocess.run(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", "-"],
                input=mp4,
                check=True,
                capture_output=True,
                timeout=30,
            )
            streams = json.loads(result.stdout)["streams"]
            self.assertIn("h264", [stream["codec_name"] for stream in streams])
            self.assertIn("aac", [stream["codec_name"] for stream in streams])
            self.assertIn("mov_text", [stream["codec_name"] for stream in streams])


if __name__ == "__main__":
    unittest.main()
