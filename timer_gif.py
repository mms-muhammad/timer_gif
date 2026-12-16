"""Генерация анимированных таймеров: GIF и PNG-кадры для Scratch.

Модуль не зависит от Flask: его можно использовать и запускать отдельно.
"""
from __future__ import annotations

import colorsys
import io
import math
import os
import re
import zipfile
from dataclasses import dataclass
from typing import Iterable

from PIL import Image, ImageDraw, ImageFilter, ImageFont


MIN_SECONDS = 1
MAX_SECONDS = 30 * 60
SUPPORTED_FPS = (1, 5)
SIZES = (128, 256, 384, 512)

# Ограничения защищают компьютер от случайно огромных заказов.
MAX_FRAMES = 2000
MAX_PIXELS = 100_000_000


class TimerError(ValueError):
    """Ошибка, которую можно показать пользователю простыми словами."""


# ---------------------------------------------------------------------------
# Время: разбор и красивый вывод
# ---------------------------------------------------------------------------

_UNIT_SECONDS = {
    # часы
    "часов": 3600,
    "часа": 3600,
    "час": 3600,
    "ч": 3600,
    "hours": 3600,
    "hour": 3600,
    "h": 3600,
    # минуты
    "минут": 60,
    "минуты": 60,
    "минута": 60,
    "мин": 60,
    "м": 60,
    "minutes": 60,
    "minute": 60,
    "mins": 60,
    "min": 60,
    "m": 60,
    # секунды
    "секунд": 1,
    "секунды": 1,
    "секунда": 1,
    "сек": 1,
    "с": 1,
    "seconds": 1,
    "second": 1,
    "secs": 1,
    "sec": 1,
    "s": 1,
}

_UNIT_RE = re.compile(
    r"(?P<num>\d+(?:[.,]\d+)?)\s*(?P<unit>"
    + "|".join(re.escape(key) for key in sorted(_UNIT_SECONDS, key=len, reverse=True))
    + r")",
    re.IGNORECASE,
)
_AND_RE = re.compile(r"(?<!\w)(?:и|and)(?!\w)", re.IGNORECASE)

_PARSE_HELP = "Не понял время. Примеры: 59с, 1м 59с, 1:59, 119."


def _extra_text_ok(text: str) -> bool:
    """Между единицами времени допустимы только пробелы и знаки-разделители."""
    text = _AND_RE.sub(" ", text)
    return re.fullmatch(r"[\s,.;+]*", text) is not None


def parse_time(text: str) -> int:
    """Вернуть количество секунд из строки вида «1м 59с», «1:59» или «119»."""
    if not isinstance(text, str):
        raise TimerError("Напиши время цифрами, например: 1м 59с.")

    normalized = text.strip().lower().replace("ё", "е").replace("\u00a0", " ")
    if not normalized:
        raise TimerError("Напиши время, например: 1м 59с.")

    # Формат часов: 1:59 или 1:02:03.
    if ":" in normalized:
        parts = [part.strip() for part in normalized.split(":")]
        if len(parts) not in (2, 3) or not all(part.isdigit() for part in parts):
            raise TimerError(_PARSE_HELP)
        numbers = [int(part) for part in parts]
        if len(numbers) == 2:
            minutes, seconds = numbers
            if seconds > 59:
                raise TimerError(
                    "В формате 1:59 число после двоеточия должно быть меньше 60."
                )
            total = minutes * 60 + seconds
        else:
            hours, minutes, seconds = numbers
            if minutes > 59 or seconds > 59:
                raise TimerError(
                    "В формате 1:02:03 минуты и секунды должны быть меньше 60."
                )
            total = hours * 3600 + minutes * 60 + seconds
        if total <= 0:
            raise TimerError("Минимум — 1 секунда.")
        return total

    # Просто число без единиц — это секунды.
    if normalized.isdigit():
        total = int(normalized)
        if total <= 0:
            raise TimerError("Минимум — 1 секунда.")
        return total

    matches = list(_UNIT_RE.finditer(normalized))
    if not matches:
        raise TimerError(_PARSE_HELP)

    total = 0.0
    position = 0
    for match in matches:
        if not _extra_text_ok(normalized[position:match.start()]):
            raise TimerError(_PARSE_HELP)
        number = float(match.group("num").replace(",", "."))
        total += number * _UNIT_SECONDS[match.group("unit").lower()]
        position = match.end()
    if not _extra_text_ok(normalized[position:]):
        raise TimerError(_PARSE_HELP)

    total_seconds = int(round(total))
    if total_seconds <= 0:
        raise TimerError("Минимум — 1 секунда.")
    return total_seconds


def format_clock(total_seconds: int) -> str:
    """Отформатировать секунды как 1:59 или 1:02:03."""
    hours, rest = divmod(int(total_seconds), 3600)
    minutes, seconds = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def ensure_supported(seconds: int) -> None:
    if seconds < MIN_SECONDS:
        raise TimerError("Минимум — 1 секунда.")
    if seconds > MAX_SECONDS:
        raise TimerError("Слишком долго! Максимум — 30 минут.")


# ---------------------------------------------------------------------------
# Цвета и темы
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Theme:
    id: str
    name: str
    top: str
    bottom: str
    accent: str
    secondary: str
    text: str
    track: str
    shadow: str
    swatch: str
    rainbow: bool = False


THEME_LIST: tuple[Theme, ...] = (
    Theme(
        id="neon",
        name="Неон",
        top="#080d1c",
        bottom="#22124d",
        accent="#2ce5ff",
        secondary="#a855f7",
        text="#f8fafc",
        track="#202a5a",
        shadow="#000000",
        swatch="linear-gradient(135deg,#080d1c,#2ce5ff 55%,#a855f7)",
    ),
    Theme(
        id="fire",
        name="Огонь",
        top="#1b0704",
        bottom="#4a0f07",
        accent="#ffb347",
        secondary="#ff4d3d",
        text="#fff8f0",
        track="#6b1f12",
        shadow="#140300",
        swatch="linear-gradient(135deg,#1b0704,#ffb347 55%,#ff4d3d)",
    ),
    Theme(
        id="ocean",
        name="Океан",
        top="#021826",
        bottom="#073b4f",
        accent="#4ddbff",
        secondary="#2ee6c8",
        text="#f0feff",
        track="#0b4a5e",
        shadow="#000000",
        swatch="linear-gradient(135deg,#021826,#4ddbff 55%,#2ee6c8)",
    ),
    Theme(
        id="space",
        name="Космос",
        top="#10041c",
        bottom="#3a0d66",
        accent="#f472ff",
        secondary="#8b9cff",
        text="#fdf4ff",
        track="#4a1b7a",
        shadow="#000000",
        swatch="linear-gradient(135deg,#10041c,#f472ff 55%,#8b9cff)",
    ),
    Theme(
        id="jungle",
        name="Джунгли",
        top="#031d13",
        bottom="#0a3a24",
        accent="#63f58f",
        secondary="#ffd84d",
        text="#f2fff6",
        track="#145033",
        shadow="#000000",
        swatch="linear-gradient(135deg,#031d13,#63f58f 55%,#ffd84d)",
    ),
    Theme(
        id="candy",
        name="Конфетти",
        top="#fff1fa",
        bottom="#e9e2ff",
        accent="#ff4fa3",
        secondary="#8b5cf6",
        text="#4a0a3f",
        track="#f4b3d7",
        shadow="#ffd9ee",
        swatch="linear-gradient(135deg,#fff1fa,#ff4fa3 55%,#8b5cf6)",
    ),
    Theme(
        id="rainbow",
        name="Радуга",
        top="#070716",
        bottom="#1e1033",
        accent="#a855f7",
        secondary="#22d3ee",
        text="#ffffff",
        track="#2c2c54",
        shadow="#000000",
        swatch="linear-gradient(135deg,#ff5f6d,#ffc371,#4ade80,#38bdf8,#a855f7)",
        rainbow=True,
    ),
)
THEMES = {theme.id: theme for theme in THEME_LIST}


def themes_for_page() -> list[dict[str, str]]:
    return [
        {"id": theme.id, "name": theme.name, "swatch": theme.swatch}
        for theme in THEME_LIST
    ]


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def _mix(left: tuple[int, int, int], right: tuple[int, int, int], amount: float):
    amount = max(0.0, min(1.0, amount))
    return tuple(
        int(round(left[index] + (right[index] - left[index]) * amount))
        for index in range(3)
    )


# ---------------------------------------------------------------------------
# Шрифты
# ---------------------------------------------------------------------------

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
)


def _load_font(px: int):
    for path in _FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, px)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=px)
    except TypeError:  # очень старая версия Pillow
        return ImageFont.load_default()


def _fit_font(text: str, max_width: float, max_px: int):
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    low, high = 8, max(8, max_px)
    best = None
    while low <= high:
        middle = (low + high) // 2
        font = _load_font(middle)
        width = probe.textlength(text, font=font)
        if width <= max_width:
            best = font
            low = middle + 1
        else:
            high = middle - 1
    return best or _load_font(8)


# ---------------------------------------------------------------------------
# Рисование кадров
# ---------------------------------------------------------------------------


class TimerRenderer:
    """Рисует кадры таймера одного размера, режима и темы."""

    def __init__(
        self,
        seconds: int,
        mode: str,
        size: int,
        theme_id: str,
        fps: int,
        *,
        supersample: int | None = None,
    ):
        ensure_supported(int(seconds))
        if mode not in ("down", "up"):
            raise TimerError("Такого режима нет.")
        if size not in SIZES:
            raise TimerError("Такого размера нет.")
        if theme_id not in THEMES:
            raise TimerError("Такой цветовой темы нет.")
        if fps not in SUPPORTED_FPS:
            raise TimerError("Такой плавности нет.")

        self.seconds = int(seconds)
        self.mode = mode
        self.size = int(size)
        self.theme = THEMES[theme_id]
        self.fps = int(fps)
        self.steps = self.seconds * self.fps
        self.frame_count = self.steps + 1

        # Плавные края важнее всего у небольших картинок. Большие рисуем сразу
        # в нужном размере — так они быстрее собираются.
        if supersample is None:
            supersample = 2 if self.size <= 256 else 1
        self.supersample = max(1, int(supersample))
        self.render_size = self.size * self.supersample

        self._cx = self.render_size / 2
        self._cy = self.render_size / 2
        self._ring_radius = self.render_size * 0.39
        self._ring_width = max(2, round(self.render_size * 0.05))

        self._text_rgb = _rgb(self.theme.text)
        self._shadow_rgb = _rgb(self.theme.shadow)
        self._accent_rgb = _rgb(self.theme.accent)

        self._font = _fit_font(
            format_clock(self.seconds),
            self.render_size * 0.58,
            int(self.render_size * 0.5),
        )
        self._base = self._make_base()

    def _make_base(self) -> Image.Image:
        n = self.render_size
        theme = self.theme
        top = _rgb(theme.top)
        bottom = _rgb(theme.bottom)

        image = Image.new("RGB", (n, n), top)
        draw = ImageDraw.Draw(image)
        for y in range(n):
            draw.line(((0, y), (n, y)), fill=_mix(top, bottom, y / max(1, n - 1)))

        # Мягкие цветные пятна в углах.
        glow = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow)
        accent = _rgb(theme.accent)
        secondary = _rgb(theme.secondary)
        glow_draw.ellipse(
            (-0.45 * n, -0.55 * n, 0.45 * n, 0.35 * n),
            fill=(*accent, 85),
        )
        glow_draw.ellipse(
            (0.65 * n, 0.65 * n, 1.5 * n, 1.5 * n),
            fill=(*secondary, 75),
        )
        glow = glow.filter(ImageFilter.GaussianBlur(radius=max(3, n * 0.085)))
        image = Image.alpha_composite(image.convert("RGBA"), glow)

        # Лёгкий полупрозрачный круг в центре.
        disc = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        disc_draw = ImageDraw.Draw(disc)
        disc_radius = self._ring_radius - self._ring_width - n * 0.02
        disc_draw.ellipse(
            (
                self._cx - disc_radius,
                self._cy - disc_radius,
                self._cx + disc_radius,
                self._cy + disc_radius,
            ),
            fill=(255, 255, 255, 16),
        )
        image = Image.alpha_composite(image, disc).convert("RGB")

        # Дорожка, по которой бежит прогресс.
        draw = ImageDraw.Draw(image)
        draw.ellipse(
            (
                self._cx - self._ring_radius,
                self._cy - self._ring_radius,
                self._cx + self._ring_radius,
                self._cy + self._ring_radius,
            ),
            outline=_rgb(theme.track),
            width=self._ring_width,
        )
        return image

    def _display_seconds(self, index: int) -> int:
        if self.mode == "down":
            return (self.steps - index + self.fps - 1) // self.fps
        return index // self.fps

    def _fraction(self, index: int) -> float:
        if self.mode == "down":
            return max(0.0, (self.steps - index) / self.steps)
        return min(1.0, index / self.steps)

    def _accent(self, index: int) -> tuple[int, int, int]:
        if not self.theme.rainbow:
            return self._accent_rgb
        hue = (index / self.steps) if self.steps else 0.0
        red, green, blue = colorsys.hsv_to_rgb(hue % 1.0, 0.72, 1.0)
        return (round(red * 255), round(green * 255), round(blue * 255))

    def _draw_ring(self, draw: ImageDraw.ImageDraw, fraction: float, accent):
        if fraction <= 0.0005:
            return
        bbox = (
            self._cx - self._ring_radius,
            self._cy - self._ring_radius,
            self._cx + self._ring_radius,
            self._cy + self._ring_radius,
        )
        if fraction >= 0.9995:
            draw.ellipse(bbox, outline=accent, width=self._ring_width)
            return

        start_angle = -90.0
        end_angle = start_angle + 360.0 * fraction
        draw.arc(
            bbox,
            start=start_angle,
            end=end_angle,
            fill=accent,
            width=self._ring_width,
        )
        # Круглые кончики дуги.
        center_radius = self._ring_radius - self._ring_width / 2
        cap_radius = self._ring_width / 2
        for angle in (start_angle, end_angle):
            radians = math.radians(angle)
            x = self._cx + center_radius * math.cos(radians)
            y = self._cy + center_radius * math.sin(radians)
            draw.ellipse(
                (x - cap_radius, y - cap_radius, x + cap_radius, y + cap_radius),
                fill=accent,
            )

    def frame(self, index: int) -> Image.Image:
        if not 0 <= index < self.frame_count:
            raise IndexError("Кадр вне диапазона.")

        image = self._base.copy()
        draw = ImageDraw.Draw(image)
        self._draw_ring(draw, self._fraction(index), self._accent(index))

        text = format_clock(self._display_seconds(index))
        left, top, right, bottom = draw.textbbox((0, 0), text, font=self._font)
        x = (self.render_size - (right - left)) / 2 - left
        y = (self.render_size - (bottom - top)) / 2 - top
        offset = max(1, round(self.render_size * 0.008))
        draw.text(
            (x + offset, y + offset),
            text,
            font=self._font,
            fill=self._shadow_rgb,
        )
        draw.text((x, y), text, font=self._font, fill=self._text_rgb)

        if self.supersample != 1:
            image = image.resize((self.size, self.size), Image.Resampling.LANCZOS)
        return image

    def frames(self) -> Iterable[Image.Image]:
        for index in range(self.frame_count):
            yield self.frame(index)


# ---------------------------------------------------------------------------
# Ограничения и сборка файлов
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RenderConfig:
    seconds: int
    mode: str = "down"
    size: int = 256
    theme: str = "neon"
    fps: int = 1


def choose_fps(
    seconds: int,
    size: int,
    requested_fps: int,
    *,
    max_frames: int = MAX_FRAMES,
    max_pixels: int = MAX_PIXELS,
) -> tuple[int, int]:
    """Подобрать плавность так, чтобы файл не получился слишком тяжёлым.

    Если «плавный» вариант не помещается в лимиты, автоматически используется
    1 кадр в секунду. Возвращает (фактический fps, количество кадров).
    """
    if requested_fps not in SUPPORTED_FPS:
        raise TimerError("Такой плавности нет.")

    candidates = [requested_fps]
    if requested_fps != 1:
        candidates.append(1)

    for fps in candidates:
        frames = seconds * fps + 1
        if frames <= max_frames and frames * size * size <= max_pixels:
            return fps, frames

    if requested_fps == 1:
        raise TimerError(
            f"Для {format_clock(seconds)} и размера {size}×{size} получится "
            "слишком тяжёлый файл. Уменьши время или выбери размер поменьше."
        )
    raise TimerError(
        f"Для {format_clock(seconds)} и размера {size}×{size} получится "
        "слишком тяжёлый файл. Уменьши время, выбери размер поменьше "
        "или режим «Чётко»."
    )


def _palette_from_samples(samples: list[Image.Image]) -> Image.Image:
    """Общая палитра, чтобы цвета не мигали от кадра к кадру."""
    thumb_size = 96
    columns = 3
    rows = math.ceil(len(samples) / columns)
    mosaic = Image.new(
        "RGB",
        (columns * thumb_size, rows * thumb_size),
        (0, 0, 0),
    )
    for position, sample in enumerate(samples):
        column = position % columns
        row = position // columns
        thumb = sample.resize(
            (thumb_size, thumb_size),
            Image.Resampling.LANCZOS,
        )
        mosaic.paste(thumb, (column * thumb_size, row * thumb_size))
    return mosaic.quantize(
        colors=256,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.NONE,
    )


def build_gif(
    config: RenderConfig,
    *,
    max_frames: int = MAX_FRAMES,
    max_pixels: int = MAX_PIXELS,
) -> tuple[bytes, dict[str, int | str]]:
    """Собрать GIF и вернуть его байты вместе с информацией о результате."""
    ensure_supported(config.seconds)
    fps, frames_count = choose_fps(
        config.seconds,
        config.size,
        config.fps,
        max_frames=max_frames,
        max_pixels=max_pixels,
    )
    renderer = TimerRenderer(
        config.seconds,
        config.mode,
        config.size,
        config.theme,
        fps,
    )

    # Несколько кадров для общей палитры.
    sample_count = 8 if renderer.theme.rainbow else 4
    sample_indexes = sorted(
        {
            round(step * renderer.steps / max(1, sample_count - 1))
            for step in range(sample_count)
        }
    )
    samples = [renderer.frame(index) for index in sample_indexes]
    palette = _palette_from_samples(samples)

    palette_frames = [
        renderer.frame(index).quantize(
            palette=palette,
            dither=Image.Dither.NONE,
        )
        for index in range(renderer.frame_count)
    ]

    frame_ms = int(1000 / fps)
    durations = [frame_ms] * renderer.frame_count
    durations[-1] = 1000  # последняя цифра задерживается на секунду

    buffer = io.BytesIO()
    palette_frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=palette_frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=2,
    )
    data = buffer.getvalue()
    info: dict[str, int | str] = {
        "seconds": config.seconds,
        "frames": renderer.frame_count,
        "fps": fps,
        "requested_fps": config.fps,
        "size": config.size,
        "mode": config.mode,
        "theme": config.theme,
        "filename": (
            f"timer-{config.seconds}s-{config.mode}-{config.size}-{config.theme}.gif"
        ),
        "bytes": len(data),
    }
    return data, info


def _frame_readme(config: RenderConfig, frames_count: int) -> str:
    if config.mode == "down":
        mode_text = "обратный отсчёт"
        first_last = (
            f"Первый кадр показывает {format_clock(config.seconds)}, "
            "последний — 0:00."
        )
    else:
        mode_text = "счёт вперёд"
        first_last = (
            f"Первый кадр показывает 0:00, "
            f"последний — {format_clock(config.seconds)}."
        )
    return (
        "Таймер для Scratch\n"
        "===================\n\n"
        f"Время: {format_clock(config.seconds)}\n"
        f"Режим: {mode_text}\n"
        f"Размер: {config.size}×{config.size}\n"
        f"Кадров в архиве: {frames_count} (по одному в секунду)\n\n"
        f"{first_last}\n\n"
        "Как добавить в Scratch:\n"
        "1. Распакуй архив.\n"
        "2. Открой спрайт и перейди на вкладку «Костюмы».\n"
        "3. Нажми «Загрузить костюм» и выбери PNG-файлы из архива "
        "(по одному или все сразу).\n"
        "4. Добавь в спрайт скрипт:\n"
        "   когда нажат флажок\n"
        "   повторять всегда\n"
        "     следующий костюм\n"
        "     ждать 1 секунд\n\n"
        "Совет: чем меньше размер картинки, тем легче проект Scratch.\n"
    )


def build_frames_zip(
    config: RenderConfig,
    *,
    max_frames: int = MAX_FRAMES,
    max_pixels: int = MAX_PIXELS,
) -> tuple[bytes, dict[str, int | str]]:
    """Собрать ZIP с PNG-кадрами (по одному кадру в секунду) для Scratch."""
    ensure_supported(config.seconds)
    frames_expected = config.seconds + 1
    if (
        frames_expected > max_frames
        or frames_expected * config.size * config.size > max_pixels
    ):
        raise TimerError(
            f"Для {format_clock(config.seconds)} и размера {config.size}×{config.size} "
            "кадры получатся слишком тяжёлыми. Уменьши время или размер."
        )

    renderer = TimerRenderer(
        config.seconds,
        config.mode,
        config.size,
        config.theme,
        1,
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for index in range(renderer.frame_count):
            png = io.BytesIO()
            renderer.frame(index).save(png, format="PNG", optimize=True)
            archive.writestr(f"frame_{index + 1:04d}.png", png.getvalue())
        archive.writestr(
            "README.txt",
            _frame_readme(config, renderer.frame_count).encode("utf-8"),
        )

    data = buffer.getvalue()
    info: dict[str, int | str] = {
        "seconds": config.seconds,
        "frames": renderer.frame_count,
        "fps": 1,
        "size": config.size,
        "mode": config.mode,
        "theme": config.theme,
        "filename": (
            f"timer-{config.seconds}s-{config.mode}-{config.size}-{config.theme}-frames.zip"
        ),
        "bytes": len(data),
    }
    return data, info
