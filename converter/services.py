"""Conversion logic: runs yt-dlp (and optional vocal removal) in a background thread."""
import importlib.util
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings
from yt_dlp import YoutubeDL

JOBS = {}
LOCK = threading.Lock()
YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# Fast vocal removal: cancel the centre channel (where vocals usually sit) above 120 Hz,
# and keep the original low end so bass and kick drum survive.
FAST_FILTER = (
    "[0:a]asplit=2[a][b];"
    "[a]lowpass=f=120[low];"
    "[b]pan=stereo|c0=c0-c1|c1=c0-c1,highpass=f=120[hi];"
    "[low][hi]amix=inputs=2:normalize=0"
)


def is_valid_url(url):
    try:
        p = urlparse(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and (p.hostname or "").lower() in YT_HOSTS


RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def safe_name(name):
    """Clean a user-typed file name so it is valid on Windows/macOS/Linux."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "")
    name = re.sub(r"\s+", " ", name).strip().strip(".").strip()[:100]
    if name.upper() in RESERVED:
        name += "_"
    return name


def demucs_available():
    return importlib.util.find_spec("demucs") is not None


def get_job(job_id):
    if not JOB_ID_RE.match(job_id):
        return None
    with LOCK:
        return JOBS.get(job_id)


def _cleanup():
    cutoff = time.time() - settings.DOWNLOAD_TTL
    with LOCK:
        old = [jid for jid, j in JOBS.items() if j["created"] < cutoff and j["state"] != "working"]
        for jid in old:
            JOBS.pop(jid, None)
            shutil.rmtree(Path(settings.DOWNLOAD_ROOT) / jid, ignore_errors=True)


def start_job(url, bitrate, playlist, minus_one=False, method="fast", name="", clip=0, start=0):
    _cleanup()
    job_id = uuid.uuid4().hex
    with LOCK:
        JOBS[job_id] = {
            "created": time.time(), "state": "working", "stage": "download", "percent": 0.0,
            "title": "", "error": "", "path": None, "filename": "",
        }
    threading.Thread(
        target=_run, args=(job_id, url, bitrate, playlist, minus_one, method, name, clip, start), daemon=True
    ).start()
    return job_id


def _update(job_id, **fields):
    with LOCK:
        JOBS[job_id].update(fields)


def _run_cmd(cmd, what="Vocal removal"):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "").strip()[-250:]
        raise RuntimeError(f"{what} failed: {tail}")


def trim_clip(src, start, length, bitrate):
    """Keep only `length` seconds beginning at `start` seconds. Keeps the same file name."""
    tmp = src.with_name(src.stem + " (clip).mp3")
    _run_cmd([
        "ffmpeg", "-y", "-ss", str(start), "-t", str(length), "-i", str(src),
        "-b:a", f"{bitrate}k", str(tmp),
    ], what="Trimming")
    if not tmp.exists() or tmp.stat().st_size < 2000:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("The start time is past the end of the song.")
    src.unlink()
    tmp.replace(src)
    return src


def rename_files(files, name):
    out = []
    for i, f in enumerate(files, 1):
        stem = name if len(files) == 1 else f"{name} {i:02d}"
        target = f.with_name(f"{stem}.mp3")
        f.replace(target)
        out.append(target)
    return out


def make_minus_one(src, bitrate, method):
    """Return the path of a vocal-free copy of src (the original is deleted)."""
    target = src.with_name(f"{src.stem} (Minus One).mp3")
    if method == "ai":
        # ffmpeg does all decoding/encoding; Demucs only ever sees a plain WAV file.
        work = src.parent / "_work"
        work.mkdir(exist_ok=True)
        wav = work / "track.wav"
        _run_cmd(["ffmpeg", "-y", "-i", str(src), "-ar", "44100", "-ac", "2", str(wav)])
        _run_cmd([
            sys.executable, "-m", "demucs", "--two-stems=vocals",
            "-o", str(work / "out"), str(wav),
        ])
        result = next((work / "out").rglob("no_vocals.wav"), None)
        if result is None:
            raise RuntimeError("Demucs did not produce an instrumental track.")
        _run_cmd(["ffmpeg", "-y", "-i", str(result), "-b:a", f"{bitrate}k", str(target)])
        shutil.rmtree(work, ignore_errors=True)
    else:
        _run_cmd([
            "ffmpeg", "-y", "-i", str(src), "-filter_complex", FAST_FILTER,
            "-b:a", f"{bitrate}k", str(target),
        ])
    src.unlink()
    return target


def _run(job_id, url, bitrate, playlist, minus_one, method, custom_name, clip, start):
    outdir = Path(settings.DOWNLOAD_ROOT) / job_id
    outdir.mkdir(parents=True, exist_ok=True)

    def hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            pct = (d.get("downloaded_bytes", 0) / total * 100) if total else 0
            title = (d.get("info_dict") or {}).get("title", "")
            _update(job_id, percent=round(pct, 1), title=title)
        elif d["status"] == "finished":
            _update(job_id, percent=100.0)

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(outdir / "%(title)s.%(ext)s"),
        "noplaylist": not playlist,
        "windowsfilenames": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(bitrate)},
            {"key": "FFmpegMetadata"},
        ],
    }
    try:
        with YoutubeDL(opts) as ydl:
            ydl.extract_info(url, download=True)
        files = sorted(outdir.glob("*.mp3"))
        if not files:
            raise RuntimeError("No MP3 was produced.")
        if clip:  # trim first so vocal removal only has to process the short clip
            _update(job_id, stage="trim", percent=100.0)
            files = [trim_clip(f, start, clip, bitrate) for f in files]
        if minus_one:
            _update(job_id, stage="minus", percent=100.0)
            files = [make_minus_one(f, bitrate, method) for f in files]
        if custom_name:
            files = rename_files(files, custom_name)
        if len(files) == 1:
            path, filename = files[0], files[0].name
        else:
            filename = f"{custom_name or 'playlist'}.zip"
            path = outdir / filename
            with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
                for f in files:
                    zf.write(f, f.name)
        _update(job_id, state="done", stage="done", path=str(path), filename=filename, percent=100.0)
    except Exception as exc:  # report any failure to the UI
        _update(job_id, state="error", error=str(exc)[:300])
