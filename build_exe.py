"""Build script for generating a standalone release executable with PyInstaller."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = ROOT_DIR / "assets"
RELEASE_DIR = ROOT_DIR / "release"
PNG_ICON = ASSETS_DIR / "icon.png"
ICO_ICON = ASSETS_DIR / "icon.ico"
ENTRY_POINT = ROOT_DIR / "src" / "main.py"
APP_NAME = "YouTubeVideoDownloader"
APP_VERSION = "1.0.0"


def ensure_ico_icon() -> Path:
    """Convert assets/icon.png to a multi-resolution Windows ICO file."""
    if not PNG_ICON.exists():
        raise FileNotFoundError(f"Missing icon source: {PNG_ICON}")
    img = Image.open(PNG_ICON).convert("RGBA")
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(ICO_ICON, format="ICO", sizes=sizes)
    return ICO_ICON


def build_executable() -> Path:
    """Run PyInstaller to produce a standalone windowed executable in dist/."""
    ico_path = ensure_ico_icon()
    data_sep = ";" if os.name == "nt" else ":"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        APP_NAME,
        "--icon",
        str(ico_path),
        "--add-data",
        f"{ASSETS_DIR}{data_sep}assets",
        "--paths",
        str(ROOT_DIR / "src"),
        "--collect-all",
        "customtkinter",
        "--collect-all",
        "yt_dlp",
        str(ENTRY_POINT),
    ]

    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT_DIR), check=True)

    exe_name = f"{APP_NAME}.exe" if os.name == "nt" else APP_NAME
    output_path = ROOT_DIR / "dist" / exe_name
    if not output_path.exists():
        raise FileNotFoundError(f"Expected executable was not created: {output_path}")
    return output_path


def _sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest for a release artifact."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def package_release(artifact: Path) -> Path:
    """Populate release/ with versioned binary, zip archive, checksums, and release notes."""
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    platform_tag = "win64" if os.name == "nt" else platform.system().lower()
    ext = ".exe" if os.name == "nt" else ""

    versioned_name = f"{APP_NAME}-v{APP_VERSION}-{platform_tag}{ext}"
    release_bin = RELEASE_DIR / versioned_name
    shutil.copy2(artifact, release_bin)

    zip_name = f"{APP_NAME}-v{APP_VERSION}-{platform_tag}.zip"
    release_zip = RELEASE_DIR / zip_name
    with zipfile.ZipFile(release_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(artifact, arcname=artifact.name)
        readme_path = ROOT_DIR / "README.md"
        if readme_path.exists():
            zf.write(readme_path, arcname="README.md")

    bin_hash = _sha256_file(release_bin)
    zip_hash = _sha256_file(release_zip)
    checksums_path = RELEASE_DIR / "SHA256SUMS.txt"
    checksums_path.write_text(
        f"{bin_hash}  {release_bin.name}\n{zip_hash}  {release_zip.name}\n",
        encoding="utf-8",
    )

    notes_path = RELEASE_DIR / "RELEASE_NOTES.md"
    notes_path.write_text(
        f"""# {APP_NAME} v{APP_VERSION}

## Highlights
- Download YouTube videos (`Best Available`, `2160p`, `1440p`, `1080p`, `720p`, `480p`, `360p`) in `MP4` or `MKV`
- Extract audio-only tracks in `MP3` or `M4A`
- Playlist detection with individual video selection
- Real-time progress bar, download speed, ETA, and FFmpeg merge status
- Custom output directory persistence and optional browser cookies (`Chrome`, `Edge`, `Firefox`, `cookies.txt`)

## Assets
- `{release_bin.name}` — Standalone Windows executable
- `{release_zip.name}` — Portable ZIP archive (executable + README)
- `SHA256SUMS.txt` — SHA-256 verification checksums

## Prerequisite
Install **FFmpeg** on your system `PATH` for 1080p+ video merging and MP3/M4A conversion:
```powershell
winget install Gyan.FFmpeg
```
""",
        encoding="utf-8",
    )
    return RELEASE_DIR


if __name__ == "__main__":
    artifact = build_executable()
    release_dir = package_release(artifact)
    size_mb = artifact.stat().st_size / (1024 * 1024)
    print(f"\nBuild complete: {artifact} ({size_mb:.1f} MB)")
    print(f"Release artifacts staged in: {release_dir}")
