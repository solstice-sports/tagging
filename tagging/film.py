"""Only the host opens the source. The analyst gets numbered, timed views."""

import base64
import hashlib
import io
import json
import math
import re
import subprocess
import tempfile
import wave
from fractions import Fraction
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def run(args, timeout=90, *, with_log=False):
    try:
        result = subprocess.run(
            args, check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout
        )
        return (result.stdout, result.stderr) if with_log else result.stdout
    except FileNotFoundError:
        raise ValueError(f"Install {args[0]} and make it available on PATH.") from None
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        detail = (e.stderr or b"").decode(errors="replace").strip()[-350:]
        if args[0] == "yt-dlp":
            detail = "Try a supported single-video link or provide a local recording."
        if with_log and "received no packets" in detail:
            raise ValueError(
                "No frames in this interval. Check adjacent pictures or request audio alone."
            ) from None
        raise ValueError(f"{args[0]} failed. {detail}") from None


def fingerprint(path):
    sha = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def youtube(url):
    p = urlparse(url)
    if p.hostname == "youtu.be":
        key = p.path.lstrip("/").split("/")[0]
    elif p.hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        key = parse_qs(p.query).get("v", [""])[0]
        if p.path.startswith(("/embed/", "/live/", "/shorts/")):
            key = p.path.split("/")[2]
    else:
        return None
    return key if re.fullmatch(r"[-_A-Za-z0-9]{11}", key) else None


def resolve(source, folder):
    if urlparse(source).scheme in ("https", "http"):
        if urlparse(source).scheme != "https":
            raise ValueError("Use an HTTPS film URL or a local file.")
        # One source, no account cookies, no user hooks, no playlists or sidecars.
        result = run(
            [
                "yt-dlp",
                "--ignore-config",
                "--no-playlist",
                "--playlist-items",
                "1",
                "--no-simulate",
                "--quiet",
                "--no-progress",
                "--no-overwrites",
                "--print",
                "after_move:filepath",
                "-o",
                str(folder / "source.%(ext)s"),
                "--",
                source,
            ],
            timeout=3600,
        )
        names = result.decode().strip().splitlines()
        if len(names) != 1:
            raise ValueError(
                "Expected one downloaded file. Supply a single film or use a local file."
            )
        path = Path(names[0]).resolve()
        if path.parent != folder:
            raise ValueError("Downloaded film is outside this game folder.")
    else:
        path = Path(source).expanduser().resolve()
    if not path.is_file():
        raise ValueError("No local film found.")
    return path


def probe(path):
    raw = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    streams = raw["streams"]
    video = next(
        (
            s
            for s in streams
            if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if not video:
        raise ValueError("This file has no video track.")
    width, height = video["width"], video["height"]
    rotation = next((r["rotation"] for r in video.get("side_data_list", []) if "rotation" in r), 0)
    if rotation % 180:
        width, height = height, width
    rate = video.get("avg_frame_rate")
    if not rate or rate == "0/0":
        rate = video.get("r_frame_rate")
    if not rate or rate == "0/0":
        raise ValueError("Cannot establish a source frame rate.")
    duration = float(raw["format"].get("duration") or video.get("duration") or 0)
    fps = float(Fraction(rate))
    # A long still frame can depress the average below the live frame rate.
    nominal_rate = video.get("r_frame_rate")
    nominal = float(Fraction(nominal_rate)) if nominal_rate and nominal_rate != "0/0" else 0
    if 0 < nominal <= 120:
        fps = max(fps, nominal)
    if not math.isfinite(duration) or duration <= 0 or fps <= 0:
        raise ValueError("Need a recording with a known duration and frame rate.")
    return {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "stream": video["index"],
        "sound": any(s["codec_type"] == "audio" for s in streams),
    }


def data_url(mime, data):
    return "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")


def source_args(path, start, end):
    return [
        "-nostdin",
        "-v",
        "error",
        "-threads",
        "2",
        "-protocol_whitelist",
        "file,pipe",
        "-ss",
        f"{start:.9f}",
        "-t",
        f"{end - start:.9f}",
        "-i",
        str(path),
    ]


def timed_video(source, meta, filters):
    return [
        "ffmpeg",
        "-copyts",
        "-start_at_zero",
        *source,
        "-v",
        "info",
        "-nostats",
        "-hide_banner",
        "-map",
        f"0:{meta['stream']}",
        "-an",
        "-vf",
        filters,
        "-fps_mode",
        "passthrough",
    ]


def interval_filter(start, end):
    # Compare integer ticks to retain a picture exactly at the left boundary.
    return f"gte(pts,ceil({start:.12f}/TB-1e-8))*lt(pts,ceil({end:.12f}/TB-1e-8))"


def picture_times(log):
    # showinfo's printed pts_time can lose precision on long recordings.
    # Read the integer timestamp and its rational time base instead.
    bases = set(re.findall(rb"config in time_base:\s*(\d+/\d+)", log))
    pts = re.findall(
        rb"\[Parsed_showinfo_\d+ @ [^]]+\]\s+n:\s*\d+\s+pts:\s*(-?\d+)\s+pts_time:",
        log,
    )
    if not pts:
        return []
    if len(bases) != 1:
        raise ValueError("Cannot establish a single frame clock.")
    tick = Fraction(bases.pop().decode())
    return [float(int(t) * tick) for t in pts]


def read(path, meta, *, start, end, fps, width, audio, crop=None):
    """Sample on the original time axis. Audio-only reads use fps=0."""
    if not (
        all(type(n) in (int, float) for n in (start, end, fps))
        and 0 <= start < end <= meta["duration"]
        and 0 <= fps <= meta["fps"] + 0.001
        and isinstance(audio, bool)
        and (fps or audio)
    ):
        raise ValueError("Need a valid interval, fps up to the source rate, and frames or sound.")
    if audio and not meta["sound"]:
        raise ValueError("No audio track. Request pictures only.")
    w, h = meta["width"], meta["height"]
    crop = [0, 0, w, h] if crop is None else crop
    if not (isinstance(crop, list) and len(crop) == 4 and all(type(n) is int for n in crop)):
        raise ValueError("Use [left,top,width,height] in original pixels.")
    x, y, cw, ch = crop
    if not (0 <= x < x + cw <= w and 0 <= y < y + ch <= h and type(width) is int and width > 0):
        raise ValueError("Crop must fit the source. Supply a positive integer width.")
    rw = min(cw, width)
    rh = max(2, round(rw * ch / cw))
    count = math.ceil((end - start) * fps - 1e-8)
    if end - start > 160 or count > 128 or count * rw * rh > 22_000_000:
        raise ValueError("Shorten or downsample. Limit 160 s, 128 frames and 22 MP per call.")
    source = source_args(path, start, end)
    items, stamps, spans = [], [], []
    if fps:
        # Sample once per time slot. After a pause in a variable-rate stream
        # there is no backlog to catch up. Input -t alone can return future
        # pictures when a seek lands in the middle of a long static frame.
        # Keep presentation timestamps on the recording clock. A seek is
        # rounded to a decoder tick, which can differ from the requested time.
        # Use the actual recording times for both selection and delivery.
        offset = 0 if fps >= meta["fps"] else 0.49999 / meta["fps"]
        origin = f"{start:.12f}"
        select = (
            f"select='{interval_filter(start, end)}*"
            f"(isnan(prev_selected_t)+gt(floor((t-{origin}+{offset})*{fps}+1e-8),"
            f"floor((prev_selected_t-{origin}+{offset})*{fps}+1e-8)))'"
        )
        vf = f"{select},crop={cw}:{ch}:{x}:{y}:exact=1,scale={rw}:{rh}:flags=lanczos,showinfo"
        frames, log = run(
            timed_video(source, meta, vf)
            + [
                "-frames:v",
                str(count),
                "-threads",
                "2",
                "-q:v",
                "3",
                "-c:v",
                "mjpeg",
                "-f",
                "image2pipe",
                "pipe:1",
            ],
            with_log=True,
        )
        times = picture_times(log)
        for i, frame in enumerate(frames.split(b"\xff\xd9")[:-1]):
            if not frame.startswith(b"\xff\xd8") or i >= len(times):
                raise ValueError("Cannot match frame to presentation time.")
            stamp = times[i]
            if not start <= stamp < end:
                continue
            slot = math.floor((stamp - start + offset) * fps + 1e-8)
            if slot >= count:
                continue
            # A sparse overview is useful, but cannot attest an entire play.
            lo = start + slot / fps
            hi = min(end, start + (slot + 1) / fps, lo + 2)
            if end - hi < 1e-7:
                hi = end
            if spans and lo <= spans[-1][1] + 1e-7:
                spans[-1][1] = hi
            elif lo < hi:
                spans.append([lo, hi])
            stamps.append(stamp)
            items.append(
                {"type": "inputImage", "imageUrl": data_url("image/jpeg", frame + b"\xff\xd9")}
            )
        if not stamps:
            raise ValueError(
                "No frames in this interval. Check adjacent pictures or request audio alone."
            )
    seconds = 0
    if audio:
        pcm = run(
            ["ffmpeg", *source]
            + [
                "-map",
                "0:a:0",
                "-vn",
                "-af",
                "aresample=async=1:first_pts=0",
                "-ac",
                "1",
                "-ar",
                "24000",
                "-f",
                "s16le",
                "pipe:1",
            ]
        )
        pcm = pcm[: 2 * round((end - start) * 24000)]
        if not pcm:
            raise ValueError("This part has no audio samples. Request pictures only.")
        wavebuf = io.BytesIO()
        with wave.open(wavebuf, "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", ""))
            wav.writeframes(pcm)
        items.append({"type": "inputAudio", "audioUrl": data_url("audio/wav", wavebuf.getvalue())})
        seconds = round(len(pcm) / 48000, 5)
    return items, {
        "start": start,
        "end": end,
        "fps": fps,
        "crop": crop,
        "size": [rw, rh],
        "frame_times": stamps,
        "picture_spans": spans,
        "audio_seconds": seconds,
    }


def smoke(path, meta, start, end):
    point = (start + end) / 2
    a = max(start, point - 0.5)
    b = min(end, point + 0.5)
    _, view = read(
        path, meta, start=a, end=b, fps=min(meta["fps"], 3), width=320, audio=meta["sound"]
    )
    return {
        "sample_at": a,
        "frames": len(view["frame_times"]),
        "audio_seconds": view["audio_seconds"],
    }


def lead_in(path, meta, start, end, dest):
    """Export a silent question. Verify every source time before exposing the file."""
    if not 0 <= start < end <= meta["duration"]:
        raise ValueError("No earlier film within the selected range.")
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"Lead-in already exists. Use {dest}.")
    with tempfile.TemporaryDirectory(dir=dest.parent) as work:
        part = Path(work) / "play.mp4"
        filters = (
            f"select='{interval_filter(start, end)}',showinfo,setpts=PTS-STARTPTS,"
            "pad=ceil(iw/2)*2:ceil(ih/2)*2"
        )
        _, log = run(
            timed_video(source_args(path, start, end), meta, filters)
            + [
                "-map_metadata",
                "-1",
                "-map_metadata:s:v",
                "-1",
                "-map_chapters",
                "-1",
                "-c:v",
                "libx264",
                "-a53cc",
                "0",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "veryfast",
                "-crf",
                "17",
                "-movflags",
                "+faststart",
                str(part),
            ],
            timeout=300,
            with_log=True,
        )
        times = picture_times(log)
        if not times:
            raise ValueError("No frames before this cutoff. Check the time or use more lead-in.")
        if not all(start <= t < end for t in times):
            raise ValueError("Cannot verify the picture times. No clip saved.")
        streams = json.loads(
            run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(part)])
        )["streams"]
        if (
            len(streams) != 1
            or streams[0]["codec_type"] != "video"
            or int(streams[0].get("nb_frames", 0)) != len(times)
        ):
            raise ValueError("Cannot verify the silent clip. No clip saved.")
        part.replace(dest)
        return max(times)


def clip(path, meta, start, end, dest):
    if not 0 <= start < end <= meta["duration"]:
        raise ValueError("Clip outside the film.")
    # FFmpeg 6.1 can return success when -n refuses an existing destination.
    dest = Path(dest)
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"Clip already exists. Use {dest}.")
    run(
        [
            "ffmpeg",
            "-n",
            *source_args(path, start, end),
            "-map",
            f"0:{meta['stream']}",
            "-map",
            "0:a:0?",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(dest),
        ],
        timeout=300,
    )
