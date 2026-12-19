"""CustomTkinter desktop interface for YouTube Video Downloader."""

from __future__ import annotations

import io
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Optional

import customtkinter as ctk
import requests
from PIL import Image, ImageTk

from downloader import (
    AUDIO_FORMATS,
    STANDARD_RESOLUTIONS,
    VIDEO_CONTAINERS,
    download_media,
    fetch_metadata,
)
from utils import (
    check_ffmpeg_available,
    classify_error,
    get_asset_path,
    get_default_download_dir,
    has_playlist_param,
    is_playlist_url,
    load_config,
    save_config,
    validate_url,
)
from version import APP_VERSION

APP_TITLE = "YouTube Video Downloader"

# Monochrome (Black in Light mode, White in Dark mode) for primary action/option controls
_MONO_BUTTON_STYLE: dict[str, Any] = {
    "fg_color": ("#111827", "#F4F4F5"),
    "hover_color": ("#27272A", "#D4D4D8"),
    "text_color": ("#FFFFFF", "#111827"),
    "text_color_disabled": ("#9CA3AF", "#71717A"),
}

_MONO_OPTION_STYLE: dict[str, Any] = {
    "fg_color": ("#111827", "#F4F4F5"),
    "button_color": ("#1F2937", "#E4E4E7"),
    "button_hover_color": ("#374151", "#D4D4D8"),
    "text_color": ("#FFFFFF", "#111827"),
    "text_color_disabled": ("#9CA3AF", "#71717A"),
}

_MONO_SEGMENT_STYLE: dict[str, Any] = {
    "fg_color": ("gray72", "gray20"),
    "selected_color": ("#111827", "#3F3F46"),
    "selected_hover_color": ("#27272A", "#52525B"),
    "unselected_color": ("gray58", "gray24"),
    "unselected_hover_color": ("gray48", "gray32"),
    "text_color": ("#FFFFFF", "#F4F4F5"),
}


class YouTubeDownloaderApp(ctk.CTk):
    """Main desktop application window."""

    def __init__(self) -> None:
        config = load_config()
        saved_theme = str(config.get("theme") or "System").strip().capitalize()
        if saved_theme not in ("System", "Dark", "Light"):
            saved_theme = "System"

        ctk.set_appearance_mode(saved_theme)
        ctk.set_default_color_theme("blue")

        super().__init__()

        self.title(f"{APP_TITLE} v{APP_VERSION}")
        self.geometry("820x740")
        self.minsize(740, 640)

        self._theme_mode = saved_theme
        self._event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._cancel_event: Optional[threading.Event] = None
        self._is_busy = False
        self._is_downloading = False
        self._current_metadata: Optional[dict[str, Any]] = None
        self._playlist_vars: list[tuple[ctk.BooleanVar, dict[str, Any]]] = []
        self._thumbnail_ref: Optional[ctk.CTkImage] = None
        self._icon_photo_ref: Optional[ImageTk.PhotoImage] = None
        self._last_saved_path: Optional[str] = None

        saved_dir = config.get("output_dir")
        if saved_dir and Path(saved_dir).exists():
            self._output_dir = str(Path(saved_dir))
        else:
            self._output_dir = str(get_default_download_dir())

        self._cookies_source = str(config.get("cookies_source") or "None")
        self._cookies_file = str(config.get("cookies_file") or "")

        self._load_window_icon()
        self._build_ui()
        self._refresh_ffmpeg_badge()
        self.after(80, self._poll_events)

    def _load_window_icon(self) -> None:
        """Load the application icon if available."""
        icon_path = get_asset_path("icon.png")
        if icon_path.exists():
            try:
                pil_icon = Image.open(icon_path)
                self._icon_photo_ref = ImageTk.PhotoImage(pil_icon)
                self.iconphoto(True, self._icon_photo_ref)
            except Exception:
                pass

    def _build_ui(self) -> None:
        """Construct all UI sections with clean spacing and responsive grid weights."""
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # 1. Header bar
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=20, pady=(16, 8), sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        icon_label = self._create_header_icon(header)
        if icon_label is not None:
            icon_label.grid(row=0, column=0, rowspan=2, padx=(0, 12), sticky="w")

        title_lbl = ctk.CTkLabel(
            header,
            text=APP_TITLE,
            font=ctk.CTkFont(size=22, weight="bold"),
            anchor="w",
        )
        title_lbl.grid(row=0, column=1, sticky="w")

        subtitle_lbl = ctk.CTkLabel(
            header,
            text=f"v{APP_VERSION}  •  Offline video & audio downloader powered by yt-dlp",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray65"),
            anchor="w",
        )
        subtitle_lbl.grid(row=1, column=1, sticky="w")

        controls_right = ctk.CTkFrame(header, fg_color="transparent")
        controls_right.grid(row=0, column=2, rowspan=2, sticky="e")

        self.ffmpeg_btn = ctk.CTkButton(
            controls_right,
            text="Checking FFmpeg...",
            width=125,
            height=28,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._show_ffmpeg_help,
        )
        self.ffmpeg_btn.pack(side="left", padx=(0, 8))

        self.theme_switch = ctk.CTkSegmentedButton(
            controls_right,
            values=["System", "Dark", "Light"],
            height=28,
            command=self._on_theme_change,
            **_MONO_SEGMENT_STYLE,
        )
        self.theme_switch.set(self._theme_mode)
        self.theme_switch.pack(side="left")

        # 2. URL Input Card
        url_card = ctk.CTkFrame(self, corner_radius=12)
        url_card.grid(row=1, column=0, padx=20, pady=6, sticky="ew")
        url_card.grid_columnconfigure(0, weight=1)

        url_row = ctk.CTkFrame(url_card, fg_color="transparent")
        url_row.grid(row=0, column=0, padx=14, pady=(14, 8), sticky="ew")
        url_row.grid_columnconfigure(0, weight=1)

        self.url_entry = ctk.CTkEntry(
            url_row,
            placeholder_text="Paste a YouTube video or playlist URL (e.g. https://www.youtube.com/watch?v=...)",
            height=38,
            font=ctk.CTkFont(size=13),
        )
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.url_entry.bind("<Return>", lambda _e: self._on_fetch_clicked())

        self.paste_btn = ctk.CTkButton(
            url_row,
            text="Paste",
            width=72,
            height=38,
            fg_color=("gray75", "gray30"),
            hover_color=("gray65", "gray40"),
            text_color=("gray10", "gray95"),
            command=self._on_paste_clicked,
        )
        self.paste_btn.grid(row=0, column=1, padx=(0, 8))

        self.fetch_btn = ctk.CTkButton(
            url_row,
            text="Fetch Info",
            width=116,
            height=38,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._on_fetch_clicked,
            **_MONO_BUTTON_STYLE,
        )
        self.fetch_btn.grid(row=0, column=2)

        opts_row = ctk.CTkFrame(url_card, fg_color="transparent")
        opts_row.grid(row=1, column=0, padx=14, pady=(0, 10), sticky="ew")

        self.include_playlist_var = ctk.BooleanVar(value=True)
        self.include_playlist_chk = ctk.CTkCheckBox(
            opts_row,
            text="Detect full playlist when URL contains &list=",
            variable=self.include_playlist_var,
            font=ctk.CTkFont(size=12),
        )
        self.include_playlist_chk.pack(side="left")

        # 3. Scrollable Content Area (Metadata + Playlist + Format + Output)
        self.content_scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.content_scroll.grid(row=2, column=0, padx=14, pady=4, sticky="nsew")
        self.content_scroll.grid_columnconfigure(0, weight=1)

        # 3a. Metadata Preview Card
        self.meta_card = ctk.CTkFrame(self.content_scroll, corner_radius=12)
        self.meta_card.grid(row=0, column=0, padx=6, pady=6, sticky="ew")
        self.meta_card.grid_columnconfigure(1, weight=1)

        self.thumb_label = ctk.CTkLabel(
            self.meta_card,
            text="No Video\nLoaded",
            width=208,
            height=117,
            corner_radius=8,
            fg_color=("gray82", "gray20"),
            font=ctk.CTkFont(size=12),
        )
        self.thumb_label.grid(row=0, column=0, rowspan=3, padx=14, pady=14, sticky="nw")

        self.meta_title_lbl = ctk.CTkLabel(
            self.meta_card,
            text="Paste a YouTube link above and click Fetch Info",
            font=ctk.CTkFont(size=15, weight="bold"),
            anchor="w",
            justify="left",
            wraplength=500,
        )
        self.meta_title_lbl.grid(row=0, column=1, padx=(0, 14), pady=(14, 4), sticky="ew")

        self.meta_channel_lbl = ctk.CTkLabel(
            self.meta_card,
            text="Channel: --",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray70"),
            anchor="w",
        )
        self.meta_channel_lbl.grid(row=1, column=1, padx=(0, 14), pady=2, sticky="ew")

        self.meta_duration_lbl = ctk.CTkLabel(
            self.meta_card,
            text="Duration: --",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray70"),
            anchor="w",
        )
        self.meta_duration_lbl.grid(row=2, column=1, padx=(0, 14), pady=(2, 14), sticky="nw")

        # 3b. Playlist Selection Card (hidden until playlist fetched)
        self.playlist_card = ctk.CTkFrame(self.content_scroll, corner_radius=12)
        self.playlist_card.grid_columnconfigure(0, weight=1)

        pl_header = ctk.CTkFrame(self.playlist_card, fg_color="transparent")
        pl_header.grid(row=0, column=0, padx=14, pady=(12, 6), sticky="ew")
        pl_header.grid_columnconfigure(0, weight=1)

        self.playlist_count_lbl = ctk.CTkLabel(
            pl_header,
            text="Playlist Videos (0 selected)",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        )
        self.playlist_count_lbl.grid(row=0, column=0, sticky="w")

        self.select_all_btn = ctk.CTkButton(
            pl_header,
            text="Select All",
            width=90,
            height=28,
            command=lambda: self._set_all_playlist_items(True),
            **_MONO_BUTTON_STYLE,
        )
        self.select_all_btn.grid(row=0, column=1, padx=(0, 6))

        self.deselect_all_btn = ctk.CTkButton(
            pl_header,
            text="Deselect All",
            width=96,
            height=28,
            fg_color=("gray75", "gray30"),
            hover_color=("gray65", "gray40"),
            text_color=("gray10", "gray95"),
            command=lambda: self._set_all_playlist_items(False),
        )
        self.deselect_all_btn.grid(row=0, column=2)

        self.playlist_scroll = ctk.CTkScrollableFrame(self.playlist_card, height=160)
        self.playlist_scroll.grid(row=1, column=0, padx=14, pady=(0, 12), sticky="ew")
        self.playlist_scroll.grid_columnconfigure(0, weight=1)

        # 3c. Format, Quality & Output Directory Card
        self.options_card = ctk.CTkFrame(self.content_scroll, corner_radius=12)
        self.options_card.grid(row=2, column=0, padx=6, pady=6, sticky="ew")
        self.options_card.grid_columnconfigure(1, weight=1)
        self.options_card.grid_columnconfigure(3, weight=1)

        ctk.CTkLabel(
            self.options_card,
            text="Media Type:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, padx=(14, 10), pady=(14, 10), sticky="w")

        self.mode_switch = ctk.CTkSegmentedButton(
            self.options_card,
            values=["Video", "Audio Only"],
            command=self._on_mode_change,
            **_MONO_SEGMENT_STYLE,
        )
        self.mode_switch.set("Video")
        self.mode_switch.grid(row=0, column=1, columnspan=3, padx=(0, 14), pady=(14, 10), sticky="w")

        self.quality_lbl = ctk.CTkLabel(
            self.options_card,
            text="Resolution:",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.quality_lbl.grid(row=1, column=0, padx=(14, 10), pady=8, sticky="w")

        self.quality_menu = ctk.CTkOptionMenu(
            self.options_card,
            values=["Best Available", *STANDARD_RESOLUTIONS],
            width=180,
            **_MONO_OPTION_STYLE,
        )
        self.quality_menu.set("1080p")
        self.quality_menu.grid(row=1, column=1, padx=(0, 14), pady=8, sticky="w")

        self.format_lbl = ctk.CTkLabel(
            self.options_card,
            text="Container:",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.format_lbl.grid(row=1, column=2, padx=(10, 10), pady=8, sticky="w")

        self.format_menu = ctk.CTkOptionMenu(
            self.options_card,
            values=list(VIDEO_CONTAINERS),
            width=140,
            **_MONO_OPTION_STYLE,
        )
        self.format_menu.set("MP4")
        self.format_menu.grid(row=1, column=3, padx=(0, 14), pady=8, sticky="w")

        ctk.CTkLabel(
            self.options_card,
            text="Save To:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=2, column=0, padx=(14, 10), pady=(8, 14), sticky="w")

        dir_row = ctk.CTkFrame(self.options_card, fg_color="transparent")
        dir_row.grid(row=2, column=1, columnspan=3, padx=(0, 14), pady=(8, 14), sticky="ew")
        dir_row.grid_columnconfigure(0, weight=1)

        self.dir_entry = ctk.CTkEntry(dir_row, height=34, font=ctk.CTkFont(size=12))
        self.dir_entry.insert(0, self._output_dir)
        self.dir_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.browse_btn = ctk.CTkButton(
            dir_row,
            text="Browse...",
            width=90,
            height=34,
            command=self._on_browse_clicked,
            **_MONO_BUTTON_STYLE,
        )
        self.browse_btn.grid(row=0, column=1, padx=(0, 6))

        self.open_dir_btn = ctk.CTkButton(
            dir_row,
            text="Open Folder",
            width=100,
            height=34,
            fg_color=("gray75", "gray30"),
            hover_color=("gray65", "gray40"),
            text_color=("gray10", "gray95"),
            command=self._on_open_folder_clicked,
        )
        self.open_dir_btn.grid(row=0, column=2)

        ctk.CTkLabel(
            self.options_card,
            text="Cookies:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=3, column=0, padx=(14, 10), pady=(0, 14), sticky="w")

        cookies_row = ctk.CTkFrame(self.options_card, fg_color="transparent")
        cookies_row.grid(row=3, column=1, columnspan=3, padx=(0, 14), pady=(0, 14), sticky="ew")
        cookies_row.grid_columnconfigure(1, weight=1)

        self.cookies_menu = ctk.CTkOptionMenu(
            cookies_row,
            values=["None", "Chrome", "Edge", "Firefox", "Brave", "Opera", "Vivaldi", "cookies.txt"],
            width=150,
            command=self._on_cookies_change,
            **_MONO_OPTION_STYLE,
        )
        self.cookies_menu.set(self._cookies_source if self._cookies_source else "None")
        self.cookies_menu.grid(row=0, column=0, padx=(0, 8), sticky="w")

        self.cookies_info_lbl = ctk.CTkLabel(
            cookies_row,
            text=self._format_cookies_hint(),
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            anchor="w",
        )
        self.cookies_info_lbl.grid(row=0, column=1, sticky="ew")

        self.cookies_browse_btn = ctk.CTkButton(
            cookies_row,
            text="Pick File...",
            width=90,
            height=28,
            command=self._on_pick_cookies_file,
            **_MONO_BUTTON_STYLE,
        )
        if self._cookies_source == "cookies.txt":
            self.cookies_browse_btn.grid(row=0, column=2, padx=(8, 0))

        # 4. Progress & Action Footer Card
        progress_card = ctk.CTkFrame(self, corner_radius=12)
        progress_card.grid(row=3, column=0, padx=20, pady=(6, 10), sticky="ew")
        progress_card.grid_columnconfigure(0, weight=1)

        stats_row = ctk.CTkFrame(progress_card, fg_color="transparent")
        stats_row.grid(row=0, column=0, padx=14, pady=(12, 4), sticky="ew")
        stats_row.grid_columnconfigure(0, weight=1)

        self.status_lbl = ctk.CTkLabel(
            stats_row,
            text="Ready.",
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w",
        )
        self.status_lbl.grid(row=0, column=0, sticky="w")

        self.metrics_lbl = ctk.CTkLabel(
            stats_row,
            text="0.0%  |  Speed: --  |  ETA: --",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray70"),
            anchor="e",
        )
        self.metrics_lbl.grid(row=0, column=1, sticky="e")

        self.progress_bar = ctk.CTkProgressBar(progress_card, height=14)
        self.progress_bar.set(0.0)
        self.progress_bar.grid(row=1, column=0, padx=14, pady=(4, 10), sticky="ew")

        action_row = ctk.CTkFrame(progress_card, fg_color="transparent")
        action_row.grid(row=2, column=0, padx=14, pady=(0, 12), sticky="ew")
        action_row.grid_columnconfigure(0, weight=1)

        legal_lbl = ctk.CTkLabel(
            action_row,
            text="For public domain, Creative Commons, or personal content only.",
            font=ctk.CTkFont(size=11),
            text_color=("gray45", "gray60"),
            anchor="w",
        )
        legal_lbl.grid(row=0, column=0, sticky="w")

        self.cancel_btn = ctk.CTkButton(
            action_row,
            text="Cancel",
            width=96,
            height=38,
            fg_color="#B91C1C",
            hover_color="#991B1B",
            state="disabled",
            command=self._on_cancel_clicked,
        )
        self.cancel_btn.grid(row=0, column=1, padx=(0, 8))

        self.download_btn = ctk.CTkButton(
            action_row,
            text="Download",
            width=150,
            height=38,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color="#16A34A",
            hover_color="#15803D",
            command=self._on_download_clicked,
        )
        self.download_btn.grid(row=0, column=2)

    def _create_header_icon(self, parent: ctk.CTkFrame) -> Optional[ctk.CTkLabel]:
        """Render the app icon inside the header if assets/icon.png exists."""
        icon_path = get_asset_path("icon.png")
        if not icon_path.exists():
            return None
        try:
            img = Image.open(icon_path)
            ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(42, 42))
            lbl = ctk.CTkLabel(parent, image=ctk_img, text="")
            lbl._image_ref = ctk_img  # Keep reference alive
            return lbl
        except Exception:
            return None

    def _refresh_ffmpeg_badge(self) -> None:
        """Update the FFmpeg status indicator button."""
        if check_ffmpeg_available():
            self.ffmpeg_btn.configure(
                text="FFmpeg Ready",
                fg_color="#15803D",
                hover_color="#166534",
            )
        else:
            self.ffmpeg_btn.configure(
                text="FFmpeg Missing",
                fg_color="#D97706",
                hover_color="#B45309",
            )

    def _show_ffmpeg_help(self) -> None:
        """Show FFmpeg detection status and installation instructions."""
        if check_ffmpeg_available():
            messagebox.showinfo(
                "FFmpeg Status",
                "FFmpeg is installed and detected on your system PATH.\n"
                "1080p+ video merging and MP3/M4A audio extraction are enabled.",
            )
        else:
            messagebox.showwarning(
                "FFmpeg Not Found",
                "FFmpeg was not detected on your system PATH.\n\n"
                "FFmpeg is required to merge 1080p+ streams and convert audio to MP3/M4A:\n"
                "• Windows: winget install Gyan.FFmpeg\n"
                "• Ubuntu/Debian: sudo apt install ffmpeg\n"
                "• Fedora: sudo dnf install ffmpeg\n"
                "• macOS: brew install ffmpeg\n\n"
                "After installing, restart this application.",
            )

    def _format_cookies_hint(self) -> str:
        """Return helper label text describing current cookie auth configuration."""
        if self._cookies_source == "None":
            return "Optional: select a browser only if YouTube asks for sign-in"
        if self._cookies_source == "cookies.txt":
            if self._cookies_file and Path(self._cookies_file).exists():
                return f"Using: {Path(self._cookies_file).name}"
            return "Pick a Netscape cookies.txt file"
        return f"Using {self._cookies_source} cookies (close {self._cookies_source} if locked)"

    def _on_cookies_change(self, choice: str) -> None:
        """Update and persist the selected cookie authentication source."""
        self._cookies_source = choice
        save_config({"cookies_source": choice})
        if choice == "cookies.txt":
            self.cookies_browse_btn.grid(row=0, column=2, padx=(8, 0))
            if not self._cookies_file or not Path(self._cookies_file).exists():
                self._on_pick_cookies_file()
        else:
            self.cookies_browse_btn.grid_forget()
        self.cookies_info_lbl.configure(text=self._format_cookies_hint())

    def _on_pick_cookies_file(self) -> None:
        """Browse for a Netscape-format cookies.txt file."""
        chosen = filedialog.askopenfilename(
            title="Select YouTube cookies.txt File",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if chosen:
            self._cookies_file = chosen
            save_config({"cookies_source": "cookies.txt", "cookies_file": chosen})
        self.cookies_info_lbl.configure(text=self._format_cookies_hint())

    def _on_theme_change(self, choice: str) -> None:
        """Switch CustomTkinter appearance mode immediately and persist selection."""
        normalized = (choice or "System").strip().capitalize()
        if normalized not in ("System", "Dark", "Light"):
            normalized = "System"

        self._theme_mode = normalized
        save_config({"theme": normalized})
        ctk.set_appearance_mode(normalized)

        # Ensure System mode immediately re-detects the OS theme and refreshes all widgets.
        if normalized == "System":
            from customtkinter.windows.widgets.appearance_mode import appearance_mode_tracker as amt

            tracker = amt.AppearanceModeTracker
            detected = tracker.detect_appearance_mode()
            if tracker.appearance_mode != detected:
                tracker.appearance_mode = detected
                tracker.update_callbacks()
        self.update_idletasks()

    def _on_mode_change(self, mode: str) -> None:
        """Toggle between Video and Audio Only controls."""
        if mode == "Audio Only":
            self.quality_lbl.configure(text="Audio Bitrate:")
            self.quality_menu.configure(values=["192 kbps (Best)"], state="disabled")
            self.quality_menu.set("192 kbps (Best)")
            self.format_lbl.configure(text="Audio Format:")
            self.format_menu.configure(values=list(AUDIO_FORMATS))
            self.format_menu.set("MP3")
        else:
            self.quality_lbl.configure(text="Resolution:")
            resolutions = (
                self._current_metadata.get("resolutions")
                if self._current_metadata
                else ["Best Available", *STANDARD_RESOLUTIONS]
            )
            self.quality_menu.configure(values=resolutions, state="normal")
            default_res = "1080p" if "1080p" in resolutions else resolutions[0]
            self.quality_menu.set(default_res)
            self.format_lbl.configure(text="Container:")
            self.format_menu.configure(values=list(VIDEO_CONTAINERS))
            self.format_menu.set("MP4")

    def _on_paste_clicked(self) -> None:
        """Paste clipboard contents into the URL input box."""
        try:
            text = self.clipboard_get().strip()
        except Exception:
            text = ""
        if text:
            self.url_entry.delete(0, "end")
            self.url_entry.insert(0, text)

    def _on_browse_clicked(self) -> None:
        """Prompt user to pick a custom download directory and persist it."""
        initial = self.dir_entry.get().strip() or self._output_dir
        chosen = filedialog.askdirectory(initialdir=initial, title="Select Download Folder")
        if chosen:
            self._output_dir = chosen
            self.dir_entry.delete(0, "end")
            self.dir_entry.insert(0, chosen)
            save_config({"output_dir": chosen})

    def _on_open_folder_clicked(self) -> None:
        """Open the configured output folder in the OS file explorer."""
        target = Path(self.dir_entry.get().strip() or self._output_dir).expanduser()
        if not target.exists():
            try:
                target.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                messagebox.showerror("Folder Error", f"Could not open folder:\n{exc}")
                return

        try:
            if sys.platform.startswith("win"):
                os.startfile(str(target))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except Exception as exc:
            messagebox.showerror("Folder Error", f"Could not open folder:\n{exc}")

    def _set_controls_busy(self, busy: bool, downloading: bool = False) -> None:
        """Enable or disable controls while metadata fetch or download is running."""
        self._is_busy = busy
        self._is_downloading = downloading
        state = "disabled" if busy else "normal"

        self.url_entry.configure(state=state)
        self.paste_btn.configure(state=state)
        self.fetch_btn.configure(state=state)
        self.include_playlist_chk.configure(state=state)
        self.mode_switch.configure(state=state)
        self.format_menu.configure(state=state)
        if not busy and self.mode_switch.get() == "Video":
            self.quality_menu.configure(state="normal")
        else:
            self.quality_menu.configure(state="disabled")
        self.dir_entry.configure(state=state)
        self.browse_btn.configure(state=state)
        self.cookies_menu.configure(state=state)
        self.cookies_browse_btn.configure(state=state)
        self.download_btn.configure(state=state)
        self.cancel_btn.configure(state="normal" if downloading else "disabled")

    def _on_fetch_clicked(self) -> None:
        """Validate URL and fetch video/playlist metadata in a background thread."""
        if self._is_busy:
            return

        url = self.url_entry.get().strip()
        if not validate_url(url):
            self._set_status("Invalid YouTube URL.", is_error=True)
            messagebox.showerror(
                "Invalid URL",
                "Please enter a valid YouTube video or playlist URL.\n\n"
                "Examples:\n"
                "• https://www.youtube.com/watch?v=dQw4w9WgXcQ\n"
                "• https://youtu.be/dQw4w9WgXcQ\n"
                "• https://www.youtube.com/playlist?list=...",
            )
            return

        include_playlist = True
        if has_playlist_param(url) and not is_playlist_url(url):
            include_playlist = bool(self.include_playlist_var.get())

        self._set_controls_busy(True, downloading=False)
        self._set_status("Fetching metadata from YouTube...")
        self.progress_bar.set(0.0)
        self.metrics_lbl.configure(text="Fetching info...")

        cookies_source = self._cookies_source
        cookies_file = self._cookies_file

        def _worker() -> None:
            try:
                metadata = fetch_metadata(
                    url,
                    include_playlist=include_playlist,
                    cookies_source=cookies_source,
                    cookies_file=cookies_file,
                )
                self._event_queue.put(("metadata_ok", metadata))
            except Exception as exc:
                self._event_queue.put(("metadata_err", classify_error(exc)))

        threading.Thread(target=_worker, name="yt-metadata-worker", daemon=True).start()

    def _load_thumbnail_async(self, thumb_url: str) -> None:
        """Download thumbnail image in a background thread for preview display."""
        if not thumb_url:
            return

        def _worker() -> None:
            try:
                resp = requests.get(thumb_url, timeout=8)
                resp.raise_for_status()
                img = Image.open(io.BytesIO(resp.content)).convert("RGB")
                img.thumbnail((208, 117), Image.Resampling.LANCZOS)
                self._event_queue.put(("thumbnail_ok", img))
            except Exception:
                self._event_queue.put(("thumbnail_err", None))

        threading.Thread(target=_worker, name="yt-thumb-worker", daemon=True).start()

    def _populate_metadata(self, meta: dict[str, Any]) -> None:
        """Update UI cards with fetched single-video or playlist metadata."""
        self._current_metadata = meta
        self.meta_title_lbl.configure(text=meta.get("title", "Untitled"))
        self.meta_channel_lbl.configure(text=f"Channel: {meta.get('uploader', 'Unknown')}")

        if meta.get("is_playlist"):
            count = meta.get("entry_count", 0)
            self.meta_duration_lbl.configure(text=f"Playlist • {count} video(s)")
            self._populate_playlist_entries(meta.get("entries") or [])
        else:
            self.meta_duration_lbl.configure(text=f"Duration: {meta.get('duration_str', 'Unknown')}")
            self._hide_playlist_panel()

        if self.mode_switch.get() == "Video":
            resolutions = meta.get("resolutions") or ["Best Available", *STANDARD_RESOLUTIONS]
            self.quality_menu.configure(values=resolutions, state="normal")
            default_res = "1080p" if "1080p" in resolutions else resolutions[0]
            self.quality_menu.set(default_res)

        self.thumb_label.configure(image=None, text="Loading\nthumbnail...")
        self._thumbnail_ref = None
        if meta.get("thumbnail"):
            self._load_thumbnail_async(meta["thumbnail"])
        else:
            self.thumb_label.configure(text="No Preview")

        self._set_status("Metadata loaded. Ready to download.")
        self.metrics_lbl.configure(text="0.0%  |  Speed: --  |  ETA: --")

    def _populate_playlist_entries(self, entries: list[dict[str, Any]]) -> None:
        """Render selectable checkboxes for every video in a fetched playlist."""
        for child in self.playlist_scroll.winfo_children():
            child.destroy()
        self._playlist_vars.clear()

        for row_idx, entry in enumerate(entries):
            var = ctk.BooleanVar(value=True)
            title = entry.get("title") or f"Video {row_idx + 1}"
            dur = entry.get("duration_str") or "--"
            label_text = f"{entry.get('index', row_idx + 1)}. {title}  [{dur}]"

            chk = ctk.CTkCheckBox(
                self.playlist_scroll,
                text=label_text,
                variable=var,
                font=ctk.CTkFont(size=12),
                command=self._update_playlist_selected_count,
            )
            chk.grid(row=row_idx, column=0, padx=6, pady=3, sticky="w")
            self._playlist_vars.append((var, entry))

        self.playlist_card.grid(row=1, column=0, padx=6, pady=6, sticky="ew")
        self._update_playlist_selected_count()

    def _hide_playlist_panel(self) -> None:
        """Hide playlist selection list for single videos."""
        for child in self.playlist_scroll.winfo_children():
            child.destroy()
        self._playlist_vars.clear()
        self.playlist_card.grid_forget()

    def _set_all_playlist_items(self, selected: bool) -> None:
        """Select or deselect all items in the playlist list."""
        for var, _entry in self._playlist_vars:
            var.set(selected)
        self._update_playlist_selected_count()

    def _update_playlist_selected_count(self) -> None:
        """Update the selected video counter label for playlists."""
        total = len(self._playlist_vars)
        selected = sum(1 for var, _entry in self._playlist_vars if var.get())
        self.playlist_count_lbl.configure(text=f"Playlist Videos ({selected} / {total} selected)")

    def _on_download_clicked(self) -> None:
        """Start downloading the selected video or playlist items."""
        if self._is_busy:
            return

        url = self.url_entry.get().strip()
        if not validate_url(url):
            self._set_status("Invalid YouTube URL.", is_error=True)
            messagebox.showerror("Invalid URL", "Please paste a valid YouTube video or playlist URL.")
            return

        out_dir = self.dir_entry.get().strip() or self._output_dir
        self._output_dir = out_dir
        save_config({"output_dir": out_dir})

        mode = self.mode_switch.get()
        if mode == "Audio Only":
            container = self.format_menu.get()
            format_id = container
        else:
            container = self.format_menu.get()
            format_id = self.quality_menu.get()

        playlist_urls: Optional[list[str]] = None
        noplaylist = False
        if self._current_metadata and self._current_metadata.get("is_playlist"):
            selected_urls = [
                entry["url"]
                for var, entry in self._playlist_vars
                if var.get() and entry.get("url")
            ]
            if not selected_urls:
                messagebox.showwarning(
                    "No Videos Selected",
                    "Please select at least one video from the playlist to download.",
                )
                return
            playlist_urls = selected_urls
        elif has_playlist_param(url) and not is_playlist_url(url):
            noplaylist = not bool(self.include_playlist_var.get())

        self._cancel_event = threading.Event()
        self._set_controls_busy(True, downloading=True)
        self.progress_bar.set(0.0)
        self._set_status("Starting download...")
        self.metrics_lbl.configure(text="0.0%  |  Speed: --  |  ETA: --")

        def _hook(payload: dict[str, Any]) -> None:
            self._event_queue.put(("download_hook", payload))

        started = download_media(
            url=url,
            format_id=format_id,
            out_path=out_dir,
            hook=_hook,
            container=container,
            playlist_urls=playlist_urls,
            cancel_event=self._cancel_event,
            noplaylist=noplaylist,
            cookies_source=self._cookies_source,
            cookies_file=self._cookies_file,
            blocking=False,
        )
        if not started:
            self._set_controls_busy(False, downloading=False)

    def _on_cancel_clicked(self) -> None:
        """Signal the active download thread to abort."""
        if self._cancel_event is not None:
            self._cancel_event.set()
            self._set_status("Cancelling download...")
            self.cancel_btn.configure(state="disabled")

    def _set_status(self, message: str, is_error: bool = False, is_success: bool = False) -> None:
        """Update the status text with semantic color cues."""
        if is_error:
            color = ("#B91C1C", "#F87171")
        elif is_success:
            color = ("#15803D", "#4ADE80")
        else:
            color = ("gray15", "gray90")
        self.status_lbl.configure(text=message, text_color=color)

    def _handle_download_hook(self, payload: dict[str, Any]) -> None:
        """Apply download progress, processing, completion, or error updates to UI."""
        status = payload.get("status")
        item_idx = payload.get("item_index")
        item_total = payload.get("item_total")
        prefix = f"[{item_idx}/{item_total}] " if item_total and item_total > 1 and item_idx else ""

        if status == "downloading":
            pct = float(payload.get("percent", 0.0))
            speed = payload.get("speed", "--")
            eta = payload.get("eta", "--")
            filename = payload.get("filename", "")
            self.progress_bar.set(max(0.0, min(1.0, pct / 100.0)))
            self._set_status(f"{prefix}Downloading {filename}".strip())
            self.metrics_lbl.configure(text=f"{pct:.1f}%  |  Speed: {speed}  |  ETA: {eta}")

        elif status == "processing":
            msg = payload.get("message") or "Processing via FFmpeg..."
            self.progress_bar.set(0.99)
            self._set_status(f"{prefix}{msg}")
            self.metrics_lbl.configure(text="99.0%  |  FFmpeg Processing...")

        elif status == "complete":
            self.progress_bar.set(1.0)
            filepath = payload.get("filepath") or payload.get("output_dir") or self._output_dir
            self._last_saved_path = filepath
            msg = payload.get("message") or "Download complete!"
            self._set_status(f"{msg} Saved to: {filepath}", is_success=True)
            self.metrics_lbl.configure(text="100.0%  |  Done")
            self._set_controls_busy(False, downloading=False)

        elif status == "cancelled":
            self.progress_bar.set(0.0)
            self._set_status("Download cancelled.", is_error=True)
            self.metrics_lbl.configure(text="Cancelled")
            self._set_controls_busy(False, downloading=False)

        elif status == "error":
            err = payload.get("error") or "Download failed."
            self.progress_bar.set(0.0)
            self._set_status(f"Error: {err}", is_error=True)
            self.metrics_lbl.configure(text="Failed")
            self._set_controls_busy(False, downloading=False)
            messagebox.showerror("Download Error", err)

    def _poll_events(self) -> None:
        """Drain queued worker events safely on the Tkinter main loop."""
        try:
            while True:
                kind, data = self._event_queue.get_nowait()
                if kind == "metadata_ok":
                    self._set_controls_busy(False, downloading=False)
                    self._populate_metadata(data)
                elif kind == "metadata_err":
                    self._set_controls_busy(False, downloading=False)
                    self._set_status(f"Error: {data}", is_error=True)
                    self.metrics_lbl.configure(text="Failed")
                    messagebox.showerror("Metadata Fetch Error", str(data))
                elif kind == "thumbnail_ok":
                    ctk_img = ctk.CTkImage(light_image=data, dark_image=data, size=data.size)
                    self._thumbnail_ref = ctk_img
                    self.thumb_label.configure(image=ctk_img, text="")
                elif kind == "thumbnail_err":
                    self.thumb_label.configure(image=None, text="Preview\nUnavailable")
                elif kind == "download_hook":
                    self._handle_download_hook(data)
        except queue.Empty:
            pass
        finally:
            try:
                if self.winfo_exists():
                    self.after(80, self._poll_events)
            except Exception:
                pass


def run_app() -> None:
    """Launch the YouTube Video Downloader desktop GUI."""
    app = YouTubeDownloaderApp()
    app.mainloop()
