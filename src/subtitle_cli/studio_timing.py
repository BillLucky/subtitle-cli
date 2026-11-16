"""Read video frame positions and suggest hard cuts on the Studio timeline."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import BinaryIO

from .core import SubtitleError

_MAX_FRAMES = 1_000_000
_PROBE_TIMEOUT = 15
_ANALYSIS_TIMEOUT = 300
_FRAME = re.compile(rb"^frame:\s*\d+\s+pts:\s*(-?\d+)\s+")
_CUT = b"lavfi.scd.time="
# A fixed filter time base lets us read integer PTS. ffmpeg's pts_time text
# rounds to six significant digits, which loses millisecond precision in long media.
_FILTER = (
    "scale=w=320:h=180:force_original_aspect_ratio=decrease,format=rgb24,"
    "settb=1/1000000,scdet=threshold=12,metadata=mode=print:file=-"
)


def _probe_rate(media: Path) -> float | None:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-select_streams",
        "V:0",
        "-show_entries",
        "stream=avg_frame_rate",
        "-of",
        "json",
        str(media),
    ]
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=_PROBE_TIMEOUT,
        )
        streams = json.loads(result.stdout)["streams"]
    except FileNotFoundError:
        raise SubtitleError("Video timing requires FFmpeg and ffprobe.") from None
    except (subprocess.SubprocessError, ValueError, KeyError):
        raise SubtitleError("Could not read video stream information.") from None

    if not streams:
        raise SubtitleError("This media has no video frames to analyse.")
    try:
        rate = Fraction(streams[0]["avg_frame_rate"])
    except (KeyError, ValueError, ZeroDivisionError):
        return None
    return float(rate) if rate > 0 else None


def _positions(output: BinaryIO) -> tuple[list[int], list[int]]:
    frames = set()
    cuts = set()
    frame_count = 0
    position = None
    for line in output:
        if line.startswith(b"frame:"):
            frame_count += 1
            if frame_count > _MAX_FRAMES:
                raise SubtitleError(
                    f"Timing analysis supports at most {_MAX_FRAMES:,} video frames."
                )
            position = None
            if match := _FRAME.match(line):
                microseconds = int(match[1])
                if microseconds >= 0:
                    position = (microseconds + 500) // 1000
                    frames.add(position)
        elif position is not None and line.startswith(_CUT):
            cuts.add(position)
    if not frames:
        raise SubtitleError("No usable video presentation timestamps were found.")
    return sorted(frames), sorted(cuts)


def inspect_timing(media: Path) -> dict:
    """Return the average frame rate, frame positions, and candidate cuts in ms."""
    media = media.absolute()
    fps = _probe_rate(media)
    command = [
        "ffmpeg",
        "-hide_banner",
        "-v",
        "error",
        "-nostats",
        "-nostdin",
        "-protocol_whitelist",
        "file,pipe",
        "-copyts",
        "-start_at_zero",
        "-i",
        str(media),
        "-map",
        "0:V:0",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        _FILTER,
        "-frames:v",
        str(_MAX_FRAMES + 1),
        "-fps_mode",
        "passthrough",
        "-f",
        "null",
        "-",
    ]
    with tempfile.TemporaryFile() as output:
        try:
            subprocess.run(
                command,
                stdout=output,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=_ANALYSIS_TIMEOUT,
            )
        except FileNotFoundError:
            raise SubtitleError("Video timing requires FFmpeg and ffprobe.") from None
        except subprocess.TimeoutExpired:
            raise SubtitleError(
                "Video timing analysis exceeded five minutes."
            ) from None
        except subprocess.CalledProcessError:
            raise SubtitleError("FFmpeg could not analyse the video timing.") from None
        output.seek(0)
        frames, cuts = _positions(output)

    return {"fps": fps, "frames": frames, "cuts": cuts}
