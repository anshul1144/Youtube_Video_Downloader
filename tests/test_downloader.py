"""Unit and smoke tests for YouTube Video Downloader."""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Add src/ to import path
SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import downloader
import utils


class TestUrlValidationAndHelpers:
    @pytest.mark.parametrize(
        "url",
        [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "http://youtube.com/watch?v=dQw4w9WgXcQ&t=42s",
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1234567890",
            "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ?si=abcdef",
            "https://www.youtube.com/shorts/abcDEF12345",
            "https://www.youtube.com/live/abcDEF12345",
            "https://www.youtube.com/embed/abcDEF12345",
            "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
            "youtube.com/watch?v=dQw4w9WgXcQ",
        ],
    )
    def test_valid_urls(self, url: str) -> None:
        assert downloader.validate_url(url) is True

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "   ",
            "not a url",
            "https://www.youtube.com/",
            "https://www.youtube.com/watch",
            "https://www.youtube.com/watch?v=short",
            "https://www.youtube.com/playlist",
            "https://vimeo.com/123456789",
            "https://example.com/watch?v=dQw4w9WgXcQ",
            "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
        ],
    )
    def test_invalid_urls(self, url: str) -> None:
        assert downloader.validate_url(url) is False

    def test_playlist_url_helpers(self) -> None:
        pl_url = "https://www.youtube.com/playlist?list=PL1234567890"
        watch_pl_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1234567890&index=2"
        single_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

        assert utils.is_playlist_url(pl_url) is True
        assert utils.is_playlist_url(watch_pl_url) is False
        assert utils.has_playlist_param(watch_pl_url) is True
        assert utils.has_playlist_param(single_url) is False

        stripped = utils.strip_playlist_param(watch_pl_url)
        assert "list=" not in stripped
        assert "index=" not in stripped
        assert "v=dQw4w9WgXcQ" in stripped

    def test_formatters(self) -> None:
        assert utils.format_duration(None) == "Unknown"
        assert utils.format_duration(65) == "01:05"
        assert utils.format_duration(3661) == "1:01:01"
        assert utils.format_bytes(1024) == "1.0 KB"
        assert utils.format_speed(2 * 1024 * 1024) == "2.0 MB/s"
        assert utils.format_eta(90) == "01:30"

    def test_classify_error(self) -> None:
        assert "FFmpeg not found" in utils.classify_error("ffmpeg not found in PATH")
        assert "HTTP 403 Forbidden" in utils.classify_error("HTTP Error 403: Forbidden")
        assert "Cookies" in utils.classify_error("Sign in to confirm you're not a bot. Use --cookies")
        assert "locked" in utils.classify_error("Could not copy Chrome cookie database")
        assert "private" in utils.classify_error("Private video. Sign in if you've been granted access")
        assert "Network error" in utils.classify_error("getaddrinfo failed")


class TestFormatOptionsAndMetadata:
    def test_common_ydl_opts_js_challenge_and_cookies(self, tmp_path: Path) -> None:
        base_opts = downloader._build_common_ydl_opts()
        assert base_opts["remote_components"] == ["ejs:github"]
        assert "deno" in base_opts["js_runtimes"]
        assert "node" in base_opts["js_runtimes"]
        assert "cookiesfrombrowser" not in base_opts

        chrome_opts = downloader._build_common_ydl_opts(cookies_source="Chrome")
        assert chrome_opts["cookiesfrombrowser"] == ("chrome",)

        cookie_file = tmp_path / "cookies.txt"
        cookie_file.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
        file_opts = downloader._build_common_ydl_opts(
            cookies_source="cookies.txt", cookies_file=str(cookie_file)
        )
        assert file_opts["cookiefile"] == str(cookie_file)

    def test_build_video_mp4_format(self) -> None:
        opts = downloader.build_ydl_format_options("1080p", container="MP4")
        assert "height<=1080" in opts["format"]
        assert opts["merge_output_format"] == "mp4"
        assert opts["postprocessors"] == []
        assert opts["requires_ffmpeg"] is True

    def test_build_video_mkv_format(self) -> None:
        opts = downloader.build_ydl_format_options("720p", container="MKV")
        assert "height<=720" in opts["format"]
        assert opts["merge_output_format"] == "mkv"
        assert opts["requires_ffmpeg"] is True

    def test_build_audio_mp3_format(self) -> None:
        opts = downloader.build_ydl_format_options("MP3", container="MP3")
        assert opts["format"] == "bestaudio/best"
        assert opts["merge_output_format"] is None
        assert opts["postprocessors"][0]["preferredcodec"] == "mp3"
        assert opts["requires_ffmpeg"] is True

    def test_fetch_metadata_invalid_url(self) -> None:
        with pytest.raises(ValueError):
            downloader.fetch_metadata("https://invalid.example.com/video")

    def test_fetch_metadata_single_video(self) -> None:
        mock_info = {
            "id": "dQw4w9WgXcQ",
            "title": "Sample Video",
            "uploader": "Sample Channel",
            "duration": 212,
            "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
            "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "formats": [
                {"vcodec": "avc1", "height": 1080},
                {"vcodec": "avc1", "height": 720},
                {"vcodec": "avc1", "height": 360},
                {"vcodec": "none", "acodec": "mp4a"},
            ],
        }
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value.extract_info.return_value = mock_info

        with patch("downloader.yt_dlp.YoutubeDL", return_value=mock_ydl):
            meta = downloader.fetch_metadata("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

        assert meta["is_playlist"] is False
        assert meta["title"] == "Sample Video"
        assert meta["duration_str"] == "03:32"
        assert "1080p" in meta["resolutions"]
        assert "720p" in meta["resolutions"]
        assert "360p" in meta["resolutions"]

    def test_fetch_metadata_playlist(self) -> None:
        mock_info = {
            "_type": "playlist",
            "id": "PL1234567890",
            "title": "Test Playlist",
            "uploader": "Playlist Creator",
            "entries": [
                {"id": "vid11111111", "title": "First Video", "duration": 60},
                {"id": "vid22222222", "title": "Second Video", "duration": 120},
            ],
        }
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value.extract_info.return_value = mock_info

        with patch("downloader.yt_dlp.YoutubeDL", return_value=mock_ydl):
            meta = downloader.fetch_metadata("https://www.youtube.com/playlist?list=PL1234567890")

        assert meta["is_playlist"] is True
        assert meta["entry_count"] == 2
        assert meta["entries"][0]["url"] == "https://www.youtube.com/watch?v=vid11111111"
        assert meta["entries"][1]["duration_str"] == "02:00"


class TestDownloadMedia:
    def test_download_media_rejects_invalid_url(self, tmp_path: Path) -> None:
        events: list[dict] = []
        ok = downloader.download_media("bad-url", "720p", str(tmp_path), hook=events.append, blocking=True)
        assert ok is False
        assert events[-1]["status"] == "error"

    def test_download_media_missing_ffmpeg_blocks_mp3(self, tmp_path: Path) -> None:
        events: list[dict] = []
        with patch("downloader.check_ffmpeg_available", return_value=False):
            ok = downloader.download_media(
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "MP3",
                str(tmp_path),
                hook=events.append,
                container="MP3",
                blocking=True,
            )
        assert ok is False
        assert events[-1]["status"] == "error"
        assert "FFmpeg not found" in events[-1]["error"]

    def test_download_media_progress_and_complete(self, tmp_path: Path) -> None:
        events: list[dict] = []

        class FakeYDL:
            def __init__(self, opts: dict) -> None:
                self.opts = opts

            def __enter__(self) -> "FakeYDL":
                return self

            def __exit__(self, *args) -> None:
                return None

            def extract_info(self, url: str, download: bool = True) -> dict:
                for ph in self.opts["progress_hooks"]:
                    ph({
                        "status": "downloading",
                        "downloaded_bytes": 500,
                        "total_bytes": 1000,
                        "speed": 102400,
                        "eta": 5,
                        "filename": str(tmp_path / "demo.mp4"),
                    })
                    ph({"status": "finished", "filename": str(tmp_path / "demo.mp4")})
                for pph in self.opts["postprocessor_hooks"]:
                    pph({"status": "started"})
                    pph({"status": "finished", "info_dict": {"filepath": str(tmp_path / "demo.mp4")}})
                return {"requested_downloads": [{"filepath": str(tmp_path / "demo.mp4")}]}

            def prepare_filename(self, info: dict) -> str:
                return str(tmp_path / "demo.mp4")

        with patch("downloader.check_ffmpeg_available", return_value=True), patch(
            "downloader.yt_dlp.YoutubeDL", FakeYDL
        ):
            ok = downloader.download_media(
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "1080p",
                str(tmp_path),
                hook=events.append,
                container="MP4",
                blocking=True,
            )

        assert ok is True
        statuses = [e["status"] for e in events]
        assert "downloading" in statuses
        assert "processing" in statuses
        assert statuses[-1] == "complete"
        assert events[-1]["filepath"].endswith("demo.mp4")

    def test_download_media_cancel_event(self, tmp_path: Path) -> None:
        events: list[dict] = []
        cancel_event = threading.Event()
        cancel_event.set()

        ok = downloader.download_media(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "720p",
            str(tmp_path),
            hook=events.append,
            cancel_event=cancel_event,
            blocking=True,
        )
        assert ok is False
        assert events[-1]["status"] == "cancelled"


class TestGuiSmoke:
    def test_app_instantiation_and_state_updates(self, tmp_path: Path) -> None:
        from customtkinter.windows.widgets.appearance_mode import appearance_mode_tracker as amt
        from ui import YouTubeDownloaderApp

        cfg_path = tmp_path / "cfg.json"
        with patch("utils.get_config_path", return_value=cfg_path):
            app = YouTubeDownloaderApp()
            try:
                app.withdraw()
                app.update_idletasks()

                # Test switching to Audio Only and back to Video
                app._on_mode_change("Audio Only")
                assert app.format_menu.get() == "MP3"
                app._on_mode_change("Video")
                assert app.format_menu.get() == "MP4"
                assert app.cookies_menu.get() in ("None", "Chrome", "Edge", "Firefox", "Brave", "Opera", "Vivaldi", "cookies.txt")

                # Test theme switching (Light, Dark, System) and button colors
                app.theme_switch.set("Light")
                app._on_theme_change("Light")
                app.update()
                assert amt.AppearanceModeTracker.appearance_mode == 0
                assert app.cget("bg") == "gray92"
                assert app.fetch_btn._apply_appearance_mode(app.fetch_btn._fg_color) == "#111827"
                assert app.download_btn.cget("fg_color") == "#16A34A"
                assert app.cancel_btn.cget("fg_color") == "#B91C1C"

                app.theme_switch.set("Dark")
                app._on_theme_change("Dark")
                app.update()
                assert amt.AppearanceModeTracker.appearance_mode == 1
                assert app.cget("bg") == "gray14"
                assert app.fetch_btn._apply_appearance_mode(app.fetch_btn._fg_color) == "#F4F4F5"
                assert app.download_btn.cget("fg_color") == "#16A34A"
                assert app.cancel_btn.cget("fg_color") == "#B91C1C"

                with patch.object(amt.AppearanceModeTracker, "detect_appearance_mode", return_value=0):
                    app.theme_switch.set("System")
                    app._on_theme_change("System")
                    app.update()
                    assert amt.AppearanceModeTracker.appearance_mode == 0
                    assert app.cget("bg") == "gray92"

                # Test populating playlist metadata
                app._populate_metadata(
                    {
                        "is_playlist": True,
                        "title": "Sample Playlist",
                        "uploader": "Channel",
                        "entry_count": 2,
                        "thumbnail": "",
                        "resolutions": ["Best Available", "1080p", "720p"],
                        "entries": [
                            {"index": 1, "title": "Vid 1", "duration_str": "01:00", "url": "https://youtu.be/aaaaaaaaaaa"},
                            {"index": 2, "title": "Vid 2", "duration_str": "02:00", "url": "https://youtu.be/bbbbbbbbbbb"},
                        ],
                    }
                )
                assert len(app._playlist_vars) == 2
                app._set_all_playlist_items(False)
                assert "0 / 2 selected" in app.playlist_count_lbl.cget("text")
                app._set_all_playlist_items(True)
                assert "2 / 2 selected" in app.playlist_count_lbl.cget("text")

                # Test populating single video metadata
                app._populate_metadata(
                    {
                        "is_playlist": False,
                        "title": "Single Video",
                        "uploader": "Creator",
                        "duration_str": "04:20",
                        "thumbnail": "",
                        "resolutions": ["Best Available", "720p", "480p", "360p"],
                    }
                )
                assert len(app._playlist_vars) == 0
                assert app.quality_menu.get() == "Best Available"
            finally:
                app.destroy()
