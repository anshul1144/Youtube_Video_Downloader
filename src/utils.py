"""Utility helpers for URL validation, formatting, paths, and error mapping."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

CONFIG_FILENAME = ".yt_downloader_config.json"

_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
_PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,128}$")


def validate_url(url: str) -> bool:
    """Check if the string matches a valid YouTube video or playlist URL pattern."""
    if not isinstance(url, str):
        return False

    candidate = url.strip()
    if not candidate:
        return False

    if not re.match(r"^https?://", candidate, re.IGNORECASE):
        # Allow bare youtube.com/... or youtu.be/... only if it starts with a known domain
        if any(candidate.lower().startswith(host + "/") for host in _YOUTUBE_HOSTS):
            candidate = "https://" + candidate
        else:
            return False

    try:
        parsed = urlparse(candidate)
    except ValueError:
        return False

    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        return False

    path = parsed.path.rstrip("/")
    query = parse_qs(parsed.query)

    if host in {"youtu.be", "www.youtu.be"}:
        video_id = path.lstrip("/").split("/")[0]
        return bool(_VIDEO_ID_RE.match(video_id))

    if path == "/watch":
        video_ids = query.get("v", [])
        return bool(video_ids and _VIDEO_ID_RE.match(video_ids[0]))

    if path == "/playlist":
        list_ids = query.get("list", [])
        return bool(list_ids and _PLAYLIST_ID_RE.match(list_ids[0]))

    for prefix in ("/shorts/", "/live/", "/embed/", "/v/"):
        if path.startswith(prefix):
            video_id = path[len(prefix):].split("/")[0]
            return bool(_VIDEO_ID_RE.match(video_id))

    return False


def normalize_url(url: str) -> str:
    """Normalize a YouTube URL by trimming whitespace and ensuring a scheme."""
    cleaned = (url or "").strip()
    if cleaned and not re.match(r"^https?://", cleaned, re.IGNORECASE):
        cleaned = "https://" + cleaned
    return cleaned


def is_playlist_url(url: str) -> bool:
    """Return True if the URL explicitly points to a YouTube playlist page."""
    if not validate_url(url):
        return False
    parsed = urlparse(normalize_url(url))
    query = parse_qs(parsed.query)
    return parsed.path.rstrip("/") == "/playlist" and bool(query.get("list"))


def has_playlist_param(url: str) -> bool:
    """Return True if the URL contains a YouTube playlist `list` query parameter."""
    if not validate_url(url):
        return False
    parsed = urlparse(normalize_url(url))
    query = parse_qs(parsed.query)
    return bool(query.get("list"))


def strip_playlist_param(url: str) -> str:
    """Remove `list` and `index` parameters from a watch URL for single-video mode."""
    parsed = urlparse(normalize_url(url))
    query = parse_qs(parsed.query, keep_blank_values=True)
    query.pop("list", None)
    query.pop("index", None)
    new_query = urlencode(query, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def format_duration(seconds: Optional[float | int]) -> str:
    """Format duration in seconds into HH:MM:SS or MM:SS."""
    if seconds is None:
        return "Unknown"
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        return "Unknown"

    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_bytes(num_bytes: Optional[float | int]) -> str:
    """Convert byte count into a human-readable string."""
    if num_bytes is None:
        return "--"
    try:
        value = float(num_bytes)
    except (TypeError, ValueError):
        return "--"
    if value < 0:
        return "--"

    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return "--"


def format_speed(bytes_per_sec: Optional[float | int]) -> str:
    """Format download speed in bytes/sec as a human-readable string."""
    if not bytes_per_sec:
        return "--"
    formatted = format_bytes(bytes_per_sec)
    return "--" if formatted == "--" else f"{formatted}/s"


def format_eta(seconds: Optional[float | int]) -> str:
    """Format ETA in seconds as MM:SS or HH:MM:SS."""
    if seconds is None:
        return "--"
    try:
        val = int(round(float(seconds)))
    except (TypeError, ValueError):
        return "--"
    if val < 0:
        return "--"
    return format_duration(val)


def get_ffmpeg_path() -> Optional[str]:
    """Return the path to the ffmpeg executable if available on PATH."""
    return shutil.which("ffmpeg")


def check_ffmpeg_available() -> bool:
    """Return True if FFmpeg is installed and discoverable on PATH."""
    return get_ffmpeg_path() is not None


def get_default_download_dir() -> Path:
    """Return the user's default Downloads folder (or home folder fallback)."""
    downloads = Path.home() / "Downloads"
    if downloads.exists() and downloads.is_dir():
        return downloads
    return Path.home()


def ensure_directory(path: str | Path) -> Path:
    """Ensure the target output directory exists and is writable."""
    target = Path(path).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    if not target.is_dir():
        raise NotADirectoryError(f"Output path is not a directory: {target}")
    if not os.access(target, os.W_OK):
        raise PermissionError(f"Output directory is not writable: {target}")
    return target


def get_config_path() -> Path:
    """Return the path used to persist user preferences."""
    return Path.home() / CONFIG_FILENAME


def load_config() -> dict[str, Any]:
    """Load persisted application settings from disk."""
    config_path = get_config_path()
    if not config_path.exists():
        return {}
    try:
        with config_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_config(data: dict[str, Any]) -> None:
    """Persist application settings to disk safely."""
    config_path = get_config_path()
    try:
        existing = load_config()
        existing.update(data)
        with config_path.open("w", encoding="utf-8") as fh:
            json.dump(existing, fh, indent=2)
    except OSError:
        pass


def get_asset_path(filename: str) -> Path:
    """Resolve an asset file path in both development and PyInstaller builds."""
    if hasattr(sys, "_MEIPASS"):
        base_dir = Path(getattr(sys, "_MEIPASS"))
    else:
        base_dir = Path(__file__).resolve().parent.parent
    return base_dir / "assets" / filename


def classify_error(error: Exception | str) -> str:
    """Translate raw yt-dlp/system errors into clear user-facing alerts."""
    msg = str(error).strip()
    lower = msg.lower()

    if "ffmpeg" in lower and ("not found" in lower or "not installed" in lower or "ffprobe" in lower):
        return (
            "FFmpeg not found. Please install FFmpeg and ensure it is on your system PATH, "
            "then restart the app."
        )
    if "private video" in lower:
        return "This video is private and cannot be downloaded."
    if "video unavailable" in lower or "unavailable" in lower or "removed" in lower or "does not exist" in lower:
        return "This video or playlist is unavailable or has been removed."
    if any(token in lower for token in ("could not copy", "cookie database", "dpapi", "cookiesfrombrowser", "failed to decrypt")):
        return (
            "Could not read cookies from the selected browser (it may be open or locked on Windows). "
            "Close the browser and retry, try Firefox, or load a cookies.txt file."
        )
    if any(token in lower for token in ("sign in", "confirm you're not a bot", "confirm you’re not a bot", "use --cookies", "age-restricted", "login required")):
        return (
            "YouTube requires sign-in or bot verification for this video. "
            "Select your browser in the Cookies dropdown (or choose a cookies.txt file) and retry."
        )
    if "403" in lower:
        return (
            "YouTube returned HTTP 403 Forbidden. "
            "Retry the download, select Browser Cookies if required, or update yt-dlp (pip install -U yt-dlp)."
        )
    if any(token in lower for token in ("getaddrinfo", "nameresolutionerror", "timed out", "connection", "network", "unreachable")):
        return "Network error while connecting to YouTube. Check your internet connection and try again."
    if "invalid youtube url" in lower or "not a valid url" in lower:
        return "Invalid URL. Please paste a valid YouTube video or playlist link."
    if not msg:
        return "An unexpected error occurred during the operation."
    return msg
