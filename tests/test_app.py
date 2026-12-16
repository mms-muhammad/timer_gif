from __future__ import annotations

import io
import sys
import unittest
import zipfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app  # noqa: E402
from timer_gif import (  # noqa: E402
    MAX_SECONDS,
    THEME_LIST,
    RenderConfig,
    TimerError,
    TimerRenderer,
    build_frames_zip,
    build_gif,
    choose_fps,
    ensure_supported,
    format_clock,
    parse_time,
)


class ParseTimeTests(unittest.TestCase):
    def test_common_formats(self):
        cases = {
            "1м 59с": 119,
            "1м59с": 119,
            "1 m 59 s": 119,
            "1:59": 119,
            "119": 119,
            "2 минуты 30 секунд": 150,
            "1 час 2 минуты 3 секунды": 3723,
            "1ч 2м 3с": 3723,
            "1,5 мин": 90,
            "0.5 min": 30,
            "1м, 59с": 119,
            "1м и 59с": 119,
            "1:02:03": 3723,
            "01:59": 119,
            "0:01": 1,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_time(text), expected)

    def test_bad_formats_raise(self):
        for text in (
            "",
            "   ",
            "abc",
            "1м 59",
            "1:60",
            "1:75",
            "1:02:60",
            "1:2:3:4",
            "1,5",
            "0с",
            "0:00",
            "-5с",
        ):
            with self.subTest(text=text):
                with self.assertRaises(TimerError):
                    parse_time(text)

    def test_format_clock(self):
        self.assertEqual(format_clock(0), "0:00")
        self.assertEqual(format_clock(59), "0:59")
        self.assertEqual(format_clock(119), "1:59")
        self.assertEqual(format_clock(3599), "59:59")
        self.assertEqual(format_clock(3600), "1:00:00")

    def test_supported_range(self):
        ensure_supported(1)
        ensure_supported(MAX_SECONDS)
        with self.assertRaises(TimerError):
            ensure_supported(0)
        with self.assertRaises(TimerError):
            ensure_supported(MAX_SECONDS + 1)


class FpsLimitTests(unittest.TestCase):
    def test_keeps_requested_fps_when_it_fits(self):
        self.assertEqual(choose_fps(60, 128, 5, max_pixels=10**9), (5, 301))

    def test_downgrades_to_one_fps_when_too_heavy(self):
        frames_at_one = 61
        pixel_limit = frames_at_one * 128 * 128 + 1000
        self.assertEqual(
            choose_fps(60, 128, 5, max_pixels=pixel_limit),
            (1, frames_at_one),
        )

    def test_raises_when_even_one_fps_is_too_heavy(self):
        with self.assertRaises(TimerError):
            choose_fps(60, 128, 1, max_pixels=1000)

    def test_bad_fps_raises(self):
        with self.assertRaises(TimerError):
            choose_fps(10, 128, 7)


class RendererTests(unittest.TestCase):
    def test_frame_count_and_size(self):
        renderer = TimerRenderer(2, "down", 128, "neon", 1, supersample=1)
        self.assertEqual(renderer.frame_count, 3)
        first = renderer.frame(0)
        last = renderer.frame(2)
        self.assertEqual(first.size, (128, 128))
        self.assertEqual(last.size, (128, 128))
        self.assertNotEqual(first.tobytes(), last.tobytes())

    def test_count_up_renders(self):
        renderer = TimerRenderer(2, "up", 128, "ocean", 1, supersample=1)
        self.assertEqual(renderer.frame_count, 3)
        self.assertNotEqual(
            renderer.frame(0).tobytes(),
            renderer.frame(2).tobytes(),
        )

    def test_all_themes_render(self):
        for theme in THEME_LIST:
            with self.subTest(theme=theme.id):
                renderer = TimerRenderer(1, "down", 128, theme.id, 5, supersample=1)
                self.assertEqual(renderer.frame_count, 6)
                self.assertEqual(renderer.frame(0).size, (128, 128))
                self.assertEqual(renderer.frame(5).size, (128, 128))

    def test_all_sizes_render(self):
        for size in (128, 256, 384, 512):
            with self.subTest(size=size):
                renderer = TimerRenderer(1, "up", size, "neon", 1)
                self.assertEqual(renderer.frame(0).size, (size, size))

    def test_bad_parameters_raise(self):
        with self.assertRaises(TimerError):
            TimerRenderer(5, "sideways", 128, "neon", 1)
        with self.assertRaises(TimerError):
            TimerRenderer(5, "down", 100, "neon", 1)
        with self.assertRaises(TimerError):
            TimerRenderer(5, "down", 128, "pink", 1)
        with self.assertRaises(TimerError):
            TimerRenderer(5, "down", 128, "neon", 2)
        with self.assertRaises(TimerError):
            TimerRenderer(0, "down", 128, "neon", 1)


class GifTests(unittest.TestCase):
    def _open_gif(self, data: bytes) -> Image.Image:
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.format, "GIF")
        return image

    def test_build_gif_frames_and_duration(self):
        data, info = build_gif(RenderConfig(2, "down", 128, "neon", 1))
        self.assertEqual(info["frames"], 3)
        self.assertEqual(info["fps"], 1)
        self.assertIn(b"GIF", data[:6])
        image = self._open_gif(data)
        self.assertEqual(image.size, (128, 128))
        self.assertTrue(getattr(image, "is_animated", False))
        self.assertEqual(image.n_frames, 3)
        frames = []
        for index in range(image.n_frames):
            image.seek(index)
            frames.append(image.convert("RGB").tobytes())
        self.assertNotEqual(frames[0], frames[-1])
        self.assertEqual(image.info.get("loop"), 0)

    def test_smooth_fps_has_all_frames(self):
        data, info = build_gif(RenderConfig(1, "up", 128, "fire", 5))
        self.assertEqual(info["fps"], 5)
        self.assertEqual(info["frames"], 6)
        image = self._open_gif(data)
        self.assertEqual(image.n_frames, 6)
        durations = []
        for index in range(image.n_frames):
            image.seek(index)
            durations.append(image.info.get("duration"))
        self.assertEqual(durations[:5], [200] * 5)
        self.assertEqual(durations[-1], 1000)

    def test_downgrade_keeps_requested_fps_in_info(self):
        data, info = build_gif(
            RenderConfig(10, "down", 128, "neon", 5),
            max_pixels=200_000,
        )
        self.assertEqual(info["requested_fps"], 5)
        self.assertEqual(info["fps"], 1)
        self.assertEqual(info["frames"], 11)
        image = self._open_gif(data)
        self.assertEqual(image.n_frames, 11)

    def test_too_long_raises(self):
        with self.assertRaises(TimerError):
            build_gif(RenderConfig(MAX_SECONDS + 1, "down", 128, "neon", 1))

    def test_too_heavy_raises(self):
        with self.assertRaises(TimerError):
            build_gif(
                RenderConfig(5, "down", 128, "neon", 1),
                max_pixels=1000,
            )


class ZipTests(unittest.TestCase):
    def test_zip_contains_png_frames_and_readme(self):
        data, info = build_frames_zip(RenderConfig(2, "down", 128, "space", 5))
        self.assertEqual(info["frames"], 3)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = sorted(archive.namelist())
            self.assertEqual(
                names,
                ["README.txt", "frame_0001.png", "frame_0002.png", "frame_0003.png"],
            )
            self.assertIn("Таймер для Scratch", archive.read("README.txt").decode("utf-8"))
            frame = Image.open(io.BytesIO(archive.read("frame_0002.png")))
            self.assertEqual(frame.format, "PNG")
            self.assertEqual(frame.size, (128, 128))

    def test_zip_too_heavy_raises(self):
        with self.assertRaises(TimerError):
            build_frames_zip(
                RenderConfig(5, "down", 128, "neon", 1),
                max_pixels=1000,
            )


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.client = self.app.test_client()

    def test_index_page(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Таймер-ГИФ", html)
        self.assertIn('id="timerForm"', html)
        self.assertIn('id="timeInput"', html)

    def test_parse_endpoint(self):
        response = self.client.post("/api/parse", json={"time": "1м 59с"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"seconds": 119, "clock": "1:59"})

    def test_parse_error(self):
        response = self.client.post("/api/parse", json={"time": "непонятно"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    def test_parse_too_long(self):
        response = self.client.post("/api/parse", json={"time": "31м"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Слишком долго", response.get_json()["error"])

    def test_gif_endpoint(self):
        response = self.client.post(
            "/api/gif",
            json={
                "time": "2с",
                "mode": "down",
                "size": 128,
                "theme": "neon",
                "fps": 1,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "image/gif")
        self.assertEqual(response.headers["X-Frames"], "3")
        self.assertEqual(response.headers["X-Fps-Actual"], "1")
        self.assertEqual(response.headers["X-Seconds"], "2")
        image = Image.open(io.BytesIO(response.data))
        self.assertEqual(image.size, (128, 128))
        self.assertEqual(image.n_frames, 3)

    def test_gif_endpoint_smooth(self):
        response = self.client.post(
            "/api/gif",
            json={
                "time": "1с",
                "mode": "up",
                "size": 128,
                "theme": "rainbow",
                "fps": 5,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Frames"], "6")
        self.assertEqual(response.headers["X-Fps-Actual"], "5")
        image = Image.open(io.BytesIO(response.data))
        self.assertEqual(image.n_frames, 6)

    def test_gif_endpoint_defaults(self):
        response = self.client.post("/api/gif", json={"time": "1с"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Fps-Actual"], "5")
        self.assertEqual(response.headers["X-Frames"], "6")
        self.assertEqual(response.headers["X-Seconds"], "1")

    def test_gif_endpoint_errors(self):
        bad_payloads = [
            {"time": ""},
            {"time": "1с", "mode": "sideways"},
            {"time": "1с", "size": 999},
            {"time": "1с", "theme": "pink"},
            {"time": "1с", "fps": 7},
            {"time": "31м"},
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                response = self.client.post("/api/gif", json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.get_json())

    def test_frames_endpoint(self):
        response = self.client.post(
            "/api/frames",
            json={
                "time": "2с",
                "mode": "down",
                "size": 128,
                "theme": "jungle",
                "fps": 5,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/zip")
        self.assertEqual(response.headers["X-Frames"], "3")
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            png_names = sorted(
                name for name in archive.namelist() if name.endswith(".png")
            )
            self.assertEqual(
                png_names,
                ["frame_0001.png", "frame_0002.png", "frame_0003.png"],
            )

    def test_frames_endpoint_error(self):
        response = self.client.post(
            "/api/frames",
            json={"time": "31м", "size": 128},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    def test_bad_json(self):
        response = self.client.post(
            "/api/gif",
            data="not json",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())


if __name__ == "__main__":
    unittest.main()
