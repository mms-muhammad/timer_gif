"""Локальный веб-сервер «Таймер-ГИФ для Scratch» на порту 5000."""
from __future__ import annotations

import io
import os
import sys
import threading
import webbrowser

from flask import Flask, jsonify, render_template, request, send_file

from timer_gif import (
    MAX_SECONDS,
    SIZES,
    THEMES,
    RenderConfig,
    TimerError,
    build_frames_zip,
    build_gif,
    ensure_supported,
    format_clock,
    parse_time,
    themes_for_page,
)


DEFAULT_SIZE = 256
DEFAULT_THEME = "neon"
DEFAULT_FPS = 5

SIZE_LABELS = {
    128: "Маленький",
    256: "Средний",
    384: "Большой",
    512: "Огромный",
}


def _json_body() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise TimerError("Не получилось прочитать запрос. Попробуй ещё раз.")
    return payload


def _number(payload: dict, key: str, default: int, label: str) -> int:
    value = payload.get(key, default)
    if isinstance(value, bool):
        raise TimerError(f"Непонятное значение: {label}.")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise TimerError(f"Непонятное значение: {label}.") from exc


def _config_from_payload(payload: dict) -> RenderConfig:
    time_text = payload.get("time")
    if not isinstance(time_text, str) or not time_text.strip():
        raise TimerError("Напиши время, например: 1м 59с.")
    seconds = parse_time(time_text)
    ensure_supported(seconds)

    mode = payload.get("mode", "down")
    if mode not in ("down", "up"):
        raise TimerError("Такого режима нет. Выбери «Обратный отсчёт» или «Вперёд».")

    size = _number(payload, "size", DEFAULT_SIZE, "размер")
    if size not in SIZES:
        raise TimerError("Такого размера нет. Выбери 128, 256, 384 или 512.")

    theme = payload.get("theme", DEFAULT_THEME)
    if not isinstance(theme, str) or theme not in THEMES:
        raise TimerError("Такой цветовой темы нет.")

    fps = _number(payload, "fps", DEFAULT_FPS, "плавность")
    if fps not in (1, 5):
        raise TimerError("Такой плавности нет. Выбери 1 или 5 кадров в секунду.")

    return RenderConfig(
        seconds=seconds,
        mode=mode,
        size=size,
        theme=theme,
        fps=fps,
    )


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024

    @app.get("/")
    def index():
        return render_template(
            "index.html",
            themes=themes_for_page(),
            sizes=[
                {"value": size, "name": SIZE_LABELS[size]}
                for size in SIZES
            ],
            default_time="10с",
            default_size=DEFAULT_SIZE,
            default_theme=DEFAULT_THEME,
            default_fps=DEFAULT_FPS,
            max_clock=format_clock(MAX_SECONDS),
        )

    @app.post("/api/parse")
    def api_parse():
        try:
            payload = _json_body()
            time_text = payload.get("time")
            if not isinstance(time_text, str):
                raise TimerError("Напиши время, например: 1м 59с.")
            seconds = parse_time(time_text)
            ensure_supported(seconds)
            return jsonify(seconds=seconds, clock=format_clock(seconds))
        except TimerError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/gif")
    def api_gif():
        try:
            config = _config_from_payload(_json_body())
            data, info = build_gif(config)
        except TimerError as exc:
            return jsonify(error=str(exc)), 400
        except Exception:
            app.logger.exception("Не удалось создать GIF")
            return (
                jsonify(
                    error="Ой! Не получилось сделать GIF. "
                    "Попробуй другие настройки."
                ),
                500,
            )

        response = send_file(
            io.BytesIO(data),
            mimetype="image/gif",
            download_name=str(info["filename"]),
            as_attachment=False,
            max_age=0,
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Seconds"] = str(info["seconds"])
        response.headers["X-Frames"] = str(info["frames"])
        response.headers["X-Fps-Actual"] = str(info["fps"])
        response.headers["X-Fps-Requested"] = str(info["requested_fps"])
        response.headers["X-File-Size"] = str(info["bytes"])
        return response

    @app.post("/api/frames")
    def api_frames():
        try:
            config = _config_from_payload(_json_body())
            data, info = build_frames_zip(config)
        except TimerError as exc:
            return jsonify(error=str(exc)), 400
        except Exception:
            app.logger.exception("Не удалось создать кадры")
            return (
                jsonify(
                    error="Ой! Не получилось собрать кадры. "
                    "Попробуй другие настройки."
                ),
                500,
            )

        response = send_file(
            io.BytesIO(data),
            mimetype="application/zip",
            download_name=str(info["filename"]),
            as_attachment=False,
            max_age=0,
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Seconds"] = str(info["seconds"])
        response.headers["X-Frames"] = str(info["frames"])
        return response

    return app


app = create_app()


def _open_browser(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main() -> None:
    try:
        port = int(os.environ.get("PORT", "5000"))
    except ValueError:
        print("Порт должен быть числом, например PORT=5000.")
        raise SystemExit(1)

    host = os.environ.get("HOST", "127.0.0.1")
    address = f"http://127.0.0.1:{port}"

    print()
    print("  Таймер-ГИФ для Scratch")
    print(f"  Открой в браузере: {address}")
    print("  Чтобы остановить программу, нажми Ctrl+C.")
    print()

    if os.environ.get("TIMER_OPEN_BROWSER", "1") != "0":
        has_display = (
            sys.platform in ("darwin", "win32")
            or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        )
        if has_display:
            threading.Timer(1.2, _open_browser, args=(address,)).start()

    try:
        app.run(
            host=host,
            port=port,
            debug=False,
            use_reloader=False,
            threaded=True,
        )
    except OSError:
        print()
        print(f"Не получилось запуститься на порту {port}.")
        print("Возможно, этот порт уже занят. Закрой другую программу")
        print("или запусти так: PORT=5001 python3 app.py")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
