import hashlib
import io
import json
import math
import mimetypes
import re
import shutil
import subprocess
import threading
import zipfile
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .core import Cue, SubtitleError
from .formats import parse_cues, protect_dialogue_prefix, read_cues, render, validate
from .studio_quality import (
    audit,
    check_row,
    check_rows,
    delivery_profile,
    plan_reflow,
    reflow,
    require_delivery,
)
from .studio_split import suggest_split

ASSETS = Path(__file__).with_name("studio")
MAX_REQUEST = 16 * 1024 * 1024


def pair(english: list[Cue], chinese: list[Cue]) -> list[dict]:
    if [(c.start, c.end) for c in english] != [(c.start, c.end) for c in chinese]:
        raise SubtitleError(
            "The English and Chinese tracks must have identical cue timings."
        )
    return [
        {"start": en.start, "end": en.end, "en": en.text, "zh": zh.text}
        for en, zh in zip(english, chinese, strict=True)
    ]


def project(title: str, cues: list[dict], media: str = "") -> dict:
    payload = {"title": title, "cues": cues, "media": media}
    payload["id"] = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False).encode()
    ).hexdigest()[:20]
    return payload


def export_pair(payload: dict) -> tuple[str, bytes]:
    fmt = payload["format"]
    if fmt not in {"srt", "vtt"}:
        raise SubtitleError("Choose SRT or WebVTT.")
    rows = payload["cues"]
    if "profile" in payload:
        require_delivery(rows, payload["profile"], payload.get("duration"))
    else:
        check_rows(rows)
        if any("-->" in row[lang] for row in rows for lang in ("en", "zh")):
            raise SubtitleError("A cue contains invalid text or timestamps.")
    name = (
        re.sub(r"[^a-zA-Z0-9]+", "-", payload["title"]).strip("-").lower()[:80]
        or "subtitles"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for lang in ("en", "zh"):
            cues = [
                Cue(
                    row["start"],
                    row["end"],
                    protect_dialogue_prefix(row[lang].strip(), lang),
                )
                for row in rows
            ]
            validate(cues)
            archive.writestr(f"{name}.{lang}.{fmt}", render(cues, fmt))
    return name, buffer.getvalue()


def peaks(path: Path) -> list[float]:
    # Read audio only, eight bars per second. Bound memory even for long recordings.
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        "4000",
        "-f",
        "s16le",
        "-",
    ]
    result = []
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as process:
        while chunk := process.stdout.read(1000):
            samples = array("h")
            samples.frombytes(chunk)
            if samples:
                rms = (
                    math.sqrt(sum(value * value for value in samples) / len(samples))
                    / 32768
                )
                result.append(round(min(1, 2.8 * math.sqrt(rms)), 3))
        if process.wait():
            return []
    return result


def serve(args) -> None:
    if bool(args.en) != bool(args.zh):
        raise SubtitleError(
            "Supply both --en and --zh, or import a pair in the browser."
        )
    if not 1 <= args.port <= 65535:
        raise SubtitleError("Port must be between 1 and 65535.")
    media = args.media.expanduser().resolve(strict=True) if args.media else None
    if media and not media.is_file():
        raise SubtitleError("Expected a media file.")
    rows = (
        pair(read_cues(args.en.expanduser()), read_cues(args.zh.expanduser()))
        if args.en
        else []
    )
    title = args.title or (
        args.en.stem.removesuffix(".en") if args.en else "Untitled project"
    )
    initial = project(title, rows, "/media" if media else "")
    initial["mediaName"] = media.name if media else ""
    waveform = None
    waveform_lock = threading.Lock()
    host = f"127.0.0.1:{args.port}"
    origin = f"http://{host}"

    class Handler(BaseHTTPRequestHandler):
        def send_bytes(self, status, data, content_type, disposition=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            )
            if disposition:
                self.send_header("Content-Disposition", disposition)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def send_json(self, payload, status=200):
            self.send_bytes(
                status,
                json.dumps(payload, ensure_ascii=False).encode(),
                "application/json; charset=utf-8",
            )

        def allowed(self):
            return self.headers.get("Host") == host and self.headers.get("Origin") in {
                None,
                origin,
            }

        def do_GET(self):
            nonlocal waveform
            if not self.allowed():
                self.send_error(403)
                return
            path = self.path.partition("?")[0]
            try:
                if path == "/api/project":
                    self.send_json(initial)
                elif path == "/api/waveform":
                    with waveform_lock:
                        if waveform is None:
                            waveform = (
                                peaks(media) if media and shutil.which("ffmpeg") else []
                            )
                    self.send_json({"rate": 8, "peaks": waveform})
                elif path == "/media" and media:
                    self.stream_media(media)
                elif path in {"/", "/app.js", "/style.css"}:
                    file = ASSETS / ("index.html" if path == "/" else path[1:])
                    self.send_bytes(
                        200, file.read_bytes(), mimetypes.guess_type(file.name)[0]
                    )
                else:
                    self.send_error(404)
            except (BrokenPipeError, ConnectionResetError):
                pass

        do_HEAD = do_GET

        def do_POST(self):
            if (
                not self.allowed()
                or self.headers.get_content_type() != "application/json"
            ):
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_REQUEST:
                    raise SubtitleError(
                        "Request exceeds the file size limit or is empty."
                    )
                payload = json.loads(self.rfile.read(length))
                if self.path == "/api/import":
                    tracks = [
                        parse_cues(
                            payload[lang]["text"], Path(payload[lang]["name"]).suffix
                        )
                        for lang in ("en", "zh")
                    ]
                    self.send_json(
                        project(
                            payload["title"].strip()[:160] or "Untitled project",
                            pair(*tracks),
                        )
                    )
                elif self.path == "/api/export":
                    name, data = export_pair(payload)
                    self.send_bytes(
                        200,
                        data,
                        "application/zip",
                        f'attachment; filename="{name}-subtitles.zip"',
                    )
                elif self.path == "/api/quality":
                    self.send_json(
                        audit(
                            payload["cues"],
                            payload.get("profile", "general"),
                            payload.get("duration"),
                        )
                    )
                elif self.path == "/api/reflow":
                    cue = reflow(payload["cue"], payload.get("profile", "general"))
                    self.send_json({"cue": cue})
                elif self.path == "/api/reflow-plan":
                    self.send_json(
                        plan_reflow(
                            payload["cues"],
                            payload.get("profile", "general"),
                            payload.get("duration"),
                        )
                    )
                elif self.path == "/api/split":
                    cue = payload["cue"]
                    check_row(cue)
                    columns = delivery_profile(
                        payload.get("profile", "general")
                    ).columns
                    self.send_json(
                        suggest_split(cue, payload.get("preferred_ms"), columns=columns)
                    )
                else:
                    self.send_error(404)
            except (
                KeyError,
                TypeError,
                ValueError,
                AttributeError,
                SubtitleError,
            ) as error:
                message = (
                    str(error)
                    if isinstance(error, SubtitleError)
                    else "Invalid subtitle project data."
                )
                self.send_json({"error": message}, 400)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def stream_media(self, file):
            size = file.stat().st_size
            start, end = 0, size - 1
            header = self.headers.get("Range")
            if header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
                if match and any(match.groups()):
                    left, right = match.groups()
                    if left:
                        start = int(left)
                        end = min(end, int(right)) if right else end
                    else:
                        start = max(0, size - int(right))
                if not match or not any(match.groups()) or not 0 <= start <= end < size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
            self.send_response(206 if header else 200)
            self.send_header(
                "Content-Type",
                mimetypes.guess_type(file.name)[0] or "application/octet-stream",
            )
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            if header:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            with file.open("rb") as reader:
                reader.seek(start)
                remaining = end - start + 1
                while remaining and (chunk := reader.read(min(remaining, 256 * 1024))):
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"Subtitle Studio · {origin}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
