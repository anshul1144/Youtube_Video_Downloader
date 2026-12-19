"""Core yt-dlp wrapper, metadata extraction, and threaded download engine."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Optional

import yt_dlp

from utils import (
    check_ffmpeg_available,
    classify_error,
    ensure_directory,
    format_duration,
    format_eta,
    format_speed,
    is_playlist_url,
    normalize_url,
    strip_playlist_param,
    validate_url,
)

STANDARD_RESOLUTIONS = ("1080p", "720p", "480p", "360p")
ALL_RESOLUTION_CHOICES = ("Best Available", "2160p", "1440p", "1080p", "720p", "480p", "360p")
VIDEO_CONTAINERS = ("MP4", "MKV")
AUDIO_FORMATS = ("MP3", "M4A")

ProgressHook = Callable[[dict[str, Any]], None]


class DownloadCancelledError(Exception):
    """Raised inside yt-dlp progress hook when the user cancels a download."""


class _SilentLogger:
    """Suppress noisy stdout/stderr output from yt-dlp while capturing errors."""

    def __init__(self) -> None:
        self.errors: list[str] = []

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        if msg:
            self.errors.append(str(msg))


def _build_common_ydl_opts(
    cookies_source: Optional[str] = None,
    cookies_file: Optional[str] = None,
    logger: Optional[_SilentLogger] = None,
) -> dict[str, Any]:
    """Build shared yt-dlp options including JS challenge solver and optional cookies."""
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "js_runtimes": {"deno": {}, "node": {}},
        "remote_components": ["ejs:github"],
        "logger": logger or _SilentLogger(),
    }

    source_clean = (cookies_source or "").strip()
    if source_clean.lower() == "cookies.txt" and cookies_file:
        cookie_path = Path(cookies_file).expanduser()
        if cookie_path.is_file():
            opts["cookiefile"] = str(cookie_path)
    elif source_clean and source_clean.lower() not in ("none", "cookies.txt"):
        opts["cookiesfrombrowser"] = (source_clean.lower(),)

    return opts


def _extract_resolutions(formats: list[dict[str, Any]]) -> list[str]:
    """Build a sorted resolution list from yt-dlp format entries."""
    heights: set[int] = set()
    for fmt in formats or []:
        if fmt.get("vcodec") in (None, "none"):
            continue
        height = fmt.get("height")
        if isinstance(height, int) and height > 0:
            heights.add(height)

    standard_heights = [2160, 1440, 1080, 720, 480, 360]
    if not heights:
        return ["Best Available", *STANDARD_RESOLUTIONS]

    max_height = max(heights)
    available = [f"{h}p" for h in standard_heights if h in heights or (h <= max_height and h in (1080, 720, 480, 360))]
    if not available:
        available = [f"{h}p" for h in sorted(heights, reverse=True)]
    return ["Best Available", *available]


def _pick_thumbnail(info: dict[str, Any]) -> str:
    """Pick the best available thumbnail URL from a yt-dlp info dictionary."""
    if info.get("thumbnail"):
        return str(info["thumbnail"])
    thumbnails = info.get("thumbnails") or []
    for thumb in reversed(thumbnails):
        if isinstance(thumb, dict) and thumb.get("url"):
            return str(thumb["url"])
    return ""


def _build_entry_url(entry: dict[str, Any]) -> str:
    """Resolve a playable watch URL for a flat playlist entry."""
    url = entry.get("webpage_url") or entry.get("url") or ""
    if url.startswith("http"):
        return url
    entry_id = entry.get("id") or url
    if entry_id:
        return f"https://www.youtube.com/watch?v={entry_id}"
    return ""


def fetch_metadata(
    url: str,
    include_playlist: Optional[bool] = None,
    *,
    cookies_source: Optional[str] = None,
    cookies_file: Optional[str] = None,
) -> dict[str, Any]:
    """Fetch video or playlist metadata from YouTube without downloading media.

    Args:
        url: A YouTube video or playlist URL.
        include_playlist: Force playlist extraction (True) or single-video extraction (False).
            When None, playlist pages (/playlist?list=...) extract as playlists while watch URLs
            with list= default to playlist extraction unless overridden.
        cookies_source: Optional browser name (e.g. 'chrome', 'edge', 'firefox') or 'cookies.txt'.
        cookies_file: Optional path to a Netscape-format cookies.txt file.

    Returns:
        A dict containing title, thumbnail URL, duration, available resolutions,
        and playlist entries when applicable.
    """
    if not validate_url(url):
        raise ValueError("Invalid YouTube URL. Please enter a valid video or playlist URL.")

    target_url = normalize_url(url)
    use_noplaylist = include_playlist is False
    if use_noplaylist:
        target_url = strip_playlist_param(target_url)

    logger = _SilentLogger()
    ydl_opts: dict[str, Any] = {
        **_build_common_ydl_opts(cookies_source=cookies_source, cookies_file=cookies_file, logger=logger),
        "skip_download": True,
        "extract_flat": "in_playlist",
        "noplaylist": use_noplaylist,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
    except Exception as exc:
        detail = logger.errors[-1] if logger.errors else exc
        raise RuntimeError(classify_error(detail)) from exc

    if not isinstance(info, dict):
        raise RuntimeError("Unable to retrieve metadata for the provided URL.")

    is_playlist = info.get("_type") == "playlist" or (
        isinstance(info.get("entries"), list) and (include_playlist is True or is_playlist_url(target_url))
    )

    if is_playlist:
        raw_entries = list(info.get("entries") or [])
        entries: list[dict[str, Any]] = []
        for idx, entry in enumerate(raw_entries, start=1):
            if not isinstance(entry, dict):
                continue
            entry_title = entry.get("title") or f"Video {idx}"
            if entry_title in ("[Deleted video]", "[Private video]") and not entry.get("id"):
                continue
            entries.append(
                {
                    "index": idx,
                    "id": entry.get("id") or "",
                    "title": entry_title,
                    "duration": entry.get("duration"),
                    "duration_str": format_duration(entry.get("duration")),
                    "url": _build_entry_url(entry),
                    "thumbnail": _pick_thumbnail(entry),
                }
            )

        first_thumb = _pick_thumbnail(info)
        if not first_thumb and entries:
            first_thumb = entries[0].get("thumbnail", "")

        return {
            "is_playlist": True,
            "id": info.get("id") or "",
            "title": info.get("title") or "YouTube Playlist",
            "uploader": info.get("uploader") or info.get("channel") or "Unknown",
            "duration": None,
            "duration_str": f"{len(entries)} video{'s' if len(entries) != 1 else ''}",
            "thumbnail": first_thumb,
            "webpage_url": info.get("webpage_url") or target_url,
            "entry_count": len(entries),
            "entries": entries,
            "resolutions": ["Best Available", *STANDARD_RESOLUTIONS],
        }

    formats = info.get("formats") or []
    resolutions = _extract_resolutions(formats)
    duration = info.get("duration")

    return {
        "is_playlist": False,
        "id": info.get("id") or "",
        "title": info.get("title") or "Untitled Video",
        "uploader": info.get("uploader") or info.get("channel") or "Unknown",
        "duration": duration,
        "duration_str": format_duration(duration),
        "thumbnail": _pick_thumbnail(info),
        "webpage_url": info.get("webpage_url") or target_url,
        "resolutions": resolutions,
        "entries": [],
    }


def build_ydl_format_options(format_id: str, container: str = "MP4") -> dict[str, Any]:
    """Translate UI format/resolution selection into yt-dlp format & postprocessor options."""
    fmt_clean = (format_id or "Best Available").strip()
    container_upper = (container or "MP4").strip().upper()

    # Audio-only extraction via FFmpeg
    if fmt_clean.upper() in AUDIO_FORMATS or container_upper in AUDIO_FORMATS:
        codec = fmt_clean.lower() if fmt_clean.upper() in AUDIO_FORMATS else container_upper.lower()
        return {
            "format": "bestaudio/best",
            "merge_output_format": None,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": codec,
                    "preferredquality": "192",
                }
            ],
            "requires_ffmpeg": True,
            "processing_message": f"Converting audio to {codec.upper()} via FFmpeg...",
        }

    ext = "mkv" if container_upper == "MKV" else "mp4"
    height: Optional[int] = None
    if fmt_clean.lower().endswith("p") and fmt_clean[:-1].isdigit():
        height = int(fmt_clean[:-1])

    if height is not None:
        if ext == "mp4":
            yt_format = (
                f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={height}]+bestaudio/"
                f"best[height<={height}][ext=mp4]/best[height<={height}]/best"
            )
        else:
            yt_format = (
                f"bestvideo[height<={height}]+bestaudio/"
                f"best[height<={height}]/best"
            )
        requires_ffmpeg = height >= 1080 or ext == "mkv"
    elif fmt_clean.lower() in ("best", "best available", "bestvideo+bestaudio/best"):
        if ext == "mp4":
            yt_format = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best"
        else:
            yt_format = "bestvideo+bestaudio/best"
        requires_ffmpeg = True
    else:
        # Raw yt-dlp format selector passed directly
        yt_format = fmt_clean
        requires_ffmpeg = "+" in fmt_clean

    return {
        "format": yt_format,
        "merge_output_format": ext,
        "postprocessors": [],
        "requires_ffmpeg": requires_ffmpeg,
        "processing_message": f"Merging audio & video into {ext.upper()} via FFmpeg...",
    }


def _emit_hook(hook: Optional[ProgressHook], payload: dict[str, Any]) -> None:
    """Safely invoke the UI progress hook if provided."""
    if hook is not None:
        hook(payload)


def download_media(
    url: str,
    format_id: str,
    out_path: str,
    hook: Optional[ProgressHook] = None,
    *,
    container: str = "MP4",
    playlist_urls: Optional[list[str]] = None,
    cancel_event: Optional[threading.Event] = None,
    noplaylist: bool = False,
    cookies_source: Optional[str] = None,
    cookies_file: Optional[str] = None,
    blocking: bool = False,
) -> bool:
    """Execute the download in a background thread and trigger hook for UI progress updates.

    Args:
        url: YouTube video or playlist URL.
        format_id: Resolution (e.g. '1080p', '720p', 'Best Available') or audio format ('MP3', 'M4A').
        out_path: Destination directory path.
        hook: Callback receiving status dictionaries ('downloading', 'processing', 'complete',
            'cancelled', 'error').
        container: Output container ('MP4', 'MKV', 'MP3', 'M4A').
        playlist_urls: Optional list of specific video URLs to download sequentially.
        cancel_event: Optional threading.Event to cancel an active download.
        noplaylist: If True, forces single-video download for watch URLs with a list parameter.
        blocking: If True, waits for the download thread to finish before returning success bool.

    Returns:
        True if the download thread was launched (or completed successfully when blocking=True);
        False if validation failed or FFmpeg is missing (or download failed when blocking=True).
    """
    targets = [u for u in (playlist_urls or []) if validate_url(u)]
    if playlist_urls is not None and not targets:
        _emit_hook(hook, {"status": "error", "error": "No valid video URLs selected to download."})
        return False

    if not targets:
        if not validate_url(url):
            _emit_hook(hook, {"status": "error", "error": classify_error("Invalid YouTube URL")})
            return False
        target_url = strip_playlist_param(normalize_url(url)) if noplaylist else normalize_url(url)
        targets = [target_url]

    try:
        output_dir = ensure_directory(out_path)
    except Exception as exc:
        _emit_hook(hook, {"status": "error", "error": classify_error(exc)})
        return False

    fmt_opts = build_ydl_format_options(format_id, container=container)
    if fmt_opts["requires_ffmpeg"] and not check_ffmpeg_available():
        _emit_hook(
            hook,
            {
                "status": "error",
                "error": (
                    "FFmpeg not found. FFmpeg is required for 1080p+ merging and MP3/M4A conversion. "
                    "Install FFmpeg, ensure it is on your system PATH, and restart the app."
                ),
            },
        )
        return False

    result_holder = {"success": True}

    def _worker() -> None:
        total_items = len(targets)
        last_filepath = str(output_dir)

        for index, item_url in enumerate(targets, start=1):
            if cancel_event and cancel_event.is_set():
                result_holder["success"] = False
                _emit_hook(hook, {"status": "cancelled", "message": "Download cancelled by user."})
                return

            def _progress_hook(d: dict[str, Any], idx: int = index) -> None:
                if cancel_event and cancel_event.is_set():
                    raise DownloadCancelledError("Download cancelled by user.")

                status = d.get("status")
                if status == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    downloaded = d.get("downloaded_bytes") or 0
                    percent = (downloaded / total * 100.0) if total > 0 else 0.0
                    percent = max(0.0, min(99.9, percent))
                    _emit_hook(
                        hook,
                        {
                            "status": "downloading",
                            "percent": percent,
                            "speed": format_speed(d.get("speed")),
                            "eta": format_eta(d.get("eta")),
                            "downloaded_bytes": downloaded,
                            "total_bytes": total,
                            "filename": Path(d.get("filename", "")).name,
                            "item_index": idx,
                            "item_total": total_items,
                        },
                    )
                elif status == "finished":
                    nonlocal last_filepath
                    if d.get("filename"):
                        last_filepath = str(d["filename"])
                    _emit_hook(
                        hook,
                        {
                            "status": "processing",
                            "percent": 99.0,
                            "speed": "--",
                            "eta": "00:00",
                            "message": fmt_opts["processing_message"],
                            "filename": Path(last_filepath).name,
                            "item_index": idx,
                            "item_total": total_items,
                        },
                    )

            def _postprocessor_hook(d: dict[str, Any], idx: int = index) -> None:
                nonlocal last_filepath
                if cancel_event and cancel_event.is_set():
                    raise DownloadCancelledError("Download cancelled by user.")
                if d.get("status") == "finished":
                    info_dict = d.get("info_dict") or {}
                    filepath = info_dict.get("filepath") or last_filepath
                    if filepath:
                        last_filepath = str(filepath)
                elif d.get("status") == "started":
                    _emit_hook(
                        hook,
                        {
                            "status": "processing",
                            "percent": 99.0,
                            "speed": "--",
                            "eta": "00:00",
                            "message": fmt_opts["processing_message"],
                            "item_index": idx,
                            "item_total": total_items,
                        },
                    )

            logger = _SilentLogger()
            ydl_opts: dict[str, Any] = {
                **_build_common_ydl_opts(cookies_source=cookies_source, cookies_file=cookies_file, logger=logger),
                "format": fmt_opts["format"],
                "outtmpl": str(output_dir / "%(title)s.%(ext)s"),
                "noplaylist": True if (noplaylist or len(targets) > 1 or playlist_urls is not None) else False,
                "retries": 3,
                "fragment_retries": 3,
                "progress_hooks": [_progress_hook],
                "postprocessor_hooks": [_postprocessor_hook],
            }
            if fmt_opts["merge_output_format"]:
                ydl_opts["merge_output_format"] = fmt_opts["merge_output_format"]
            if fmt_opts["postprocessors"]:
                ydl_opts["postprocessors"] = fmt_opts["postprocessors"]

            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(item_url, download=True)
                    if isinstance(info, dict):
                        requested = info.get("requested_downloads") or []
                        if requested and isinstance(requested[0], dict) and requested[0].get("filepath"):
                            last_filepath = str(requested[0]["filepath"])
                        else:
                            prepared = ydl.prepare_filename(info)
                            if fmt_opts["postprocessors"]:
                                codec = fmt_opts["postprocessors"][0]["preferredcodec"]
                                prepared = str(Path(prepared).with_suffix(f".{codec}"))
                            elif fmt_opts["merge_output_format"]:
                                prepared = str(Path(prepared).with_suffix(f".{fmt_opts['merge_output_format']}"))
                            last_filepath = prepared
            except DownloadCancelledError:
                result_holder["success"] = False
                _emit_hook(hook, {"status": "cancelled", "message": "Download cancelled by user."})
                return
            except Exception as exc:
                result_holder["success"] = False
                detail = logger.errors[-1] if logger.errors else exc
                _emit_hook(hook, {"status": "error", "error": classify_error(detail)})
                return

        _emit_hook(
            hook,
            {
                "status": "complete",
                "percent": 100.0,
                "speed": "--",
                "eta": "00:00",
                "filepath": last_filepath,
                "output_dir": str(output_dir),
                "item_total": total_items,
                "message": (
                    f"Completed {total_items} downloads!"
                    if total_items > 1
                    else "Download complete!"
                ),
            },
        )

    thread = threading.Thread(target=_worker, name="yt-download-worker", daemon=True)
    thread.start()
    if blocking:
        thread.join()
        return result_holder["success"]
    return True
