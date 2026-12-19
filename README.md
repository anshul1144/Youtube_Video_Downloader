# YouTube Video Downloader (Desktop)

**Version:** 1.1.0  
**Platforms:** Windows, Linux, macOS

A lightweight desktop application for downloading YouTube videos and audio tracks for offline viewing using `yt-dlp`, `FFmpeg`, and `CustomTkinter`.

> **Legal & Compliance Notice:** Downloading copyrighted content from YouTube without permission may violate YouTube's Terms of Service and local copyright laws. This application is intended for downloading public domain, Creative Commons, or user-owned videos for personal offline use.

## Features

- **Single Video Download:** Paste a YouTube URL to fetch title, thumbnail, duration, and available resolutions.
- **Format & Quality Selection:** Download video in `1080p`, `720p`, `480p`, `360p` (or Best Available) as `MP4` / `MKV`, or extract audio-only (`MP3`, `M4A`).
- **Playlist Support:** Detect playlist URLs and select all or specific videos to download.
- **Real-Time Progress Tracking:** Progress bar with percentage, download speed, ETA, and FFmpeg merge/conversion status.
- **Custom Output Directory & Cookies:** Choose and save a preferred download folder, and optionally pass browser cookies (`Chrome`, `Edge`, `Firefox`, etc.) or `cookies.txt` for sign-in-protected videos.
- **Error Handling:** Clear alerts for invalid URLs, private/unavailable videos, missing FFmpeg, HTTP 403/sign-in errors, and network issues.

## Folder Structure

```text
├── src/
│   ├── main.py              # Application entry point
│   ├── ui.py                # GUI layout and event handlers
│   ├── downloader.py        # yt-dlp wrapper and threading logic
│   └── utils.py             # URL validation and path helpers
├── assets/
│   ├── icon.png             # Application icon (PNG)
│   └── icon.ico             # Windows executable icon (ICO)
├── tests/
│   └── test_downloader.py   # Automated unit tests
├── build_exe.py             # Standalone release executable builder
├── requirements.txt         # Python dependencies
└── README.md                # Quick-start guide
```

## Installation & Setup

### 1. Prerequisites

Install **Python 3.10+** and **FFmpeg** (required for merging 1080p+ streams and MP3/M4A audio extraction):

- **Windows:** `winget install Gyan.FFmpeg`
- **Linux (Fedora):** `sudo dnf install ffmpeg`
- **Linux (Ubuntu/Debian):** `sudo apt install ffmpeg`
- **macOS:** `brew install ffmpeg`

### 2. App Setup

```bash
python -m venv venv

# Windows:
venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
python src/main.py
```

## Packaging as a Windows Installer & Release Assets

Run the included build script to package the Windows Installer (`Setup.exe`), portable executable, ZIP archive, and SHA-256 checksums in `release/`:

```bash
pip install pyinstaller
python build_exe.py
```

To bump the version and build in one command:

```bash
python build_exe.py --version 1.2.0
```

When [Inno Setup 6](https://jrsoftware.org/isinfo.php) is installed, `build_exe.py` automatically compiles `installer.iss` into `release/YouTubeVideoDownloader-v<version>-win64-Setup.exe`, which installs the app with Start Menu & Desktop shortcuts and an entry in Windows Apps & Features.

To invoke PyInstaller directly:

```bash
pyinstaller --noconfirm --clean --onefile --windowed --name YouTubeVideoDownloader --icon=assets/icon.ico --add-data "assets;assets" --paths src --collect-all customtkinter --collect-all yt_dlp src/main.py
```

On Linux/macOS, replace `;` with `:` in `--add-data "assets:assets"`.

## Troubleshooting

- **"FFmpeg not found" error:** Ensure FFmpeg is installed and available on your system `PATH`, then restart the app.
- **Download stuck at 99%:** Normal for HD streams while FFmpeg merges separate video and audio tracks.
- **HTTP Error 403 / Sign-in required:** Update `yt-dlp` to the latest version:
  ```bash
  pip install -U yt-dlp
  ```
