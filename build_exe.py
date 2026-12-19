"""Build script for generating a standalone release executable with PyInstaller."""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
ASSETS_DIR = ROOT_DIR / "assets"
RELEASE_DIR = ROOT_DIR / "release"
VERSION_FILE = SRC_DIR / "version.py"
README_FILE = ROOT_DIR / "README.md"
PNG_ICON = ASSETS_DIR / "icon.png"
ICO_ICON = ASSETS_DIR / "icon.ico"
ENTRY_POINT = SRC_DIR / "main.py"
APP_NAME = "YouTubeVideoDownloader"


def read_app_version() -> str:
    """Read the current application version from src/version.py."""
    content = VERSION_FILE.read_text(encoding="utf-8")
    match = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', content)
    if not match:
        raise ValueError(f"Could not find APP_VERSION in {VERSION_FILE}")
    return match.group(1)


def update_app_version(new_version: str) -> str:
    """Update APP_VERSION in src/version.py and README.md."""
    cleaned = new_version.strip().lstrip("v")
    if not re.match(r"^\d+\.\d+\.\d+(?:[.-][0-9A-Za-z]+)*$", cleaned):
        raise ValueError(f"Invalid semantic version: {new_version!r}")

    VERSION_FILE.write_text(
        f'"""Single source of truth for application version."""\n\nAPP_VERSION = "{cleaned}"\n',
        encoding="utf-8",
    )
    if README_FILE.exists():
        readme_text = README_FILE.read_text(encoding="utf-8")
        updated = re.sub(
            r"(\*\*Version:\*\*\s*)([^\r\n]+)",
            rf"\g<1>{cleaned}  ",
            readme_text,
            count=1,
        )
        README_FILE.write_text(updated, encoding="utf-8")
    return cleaned


APP_VERSION = read_app_version()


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
        str(SRC_DIR),
        "--collect-all",
        "customtkinter",
        "--collect-all",
        "yt_dlp",
        "--collect-all",
        "darkdetect",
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


def package_release(artifact: Path, version: str | None = None) -> Path:
    """Populate release/ with versioned binary, zip archive, checksums, and release notes."""
    app_version = version or read_app_version()
    if RELEASE_DIR.exists():
        for existing in RELEASE_DIR.iterdir():
            if existing.is_file():
                existing.unlink()
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    platform_tag = "win64" if os.name == "nt" else platform.system().lower()
    ext = ".exe" if os.name == "nt" else ""

    versioned_name = f"{APP_NAME}-v{app_version}-{platform_tag}{ext}"
    release_bin = RELEASE_DIR / versioned_name
    shutil.copy2(artifact, release_bin)

    zip_name = f"{APP_NAME}-v{app_version}-{platform_tag}.zip"
    release_zip = RELEASE_DIR / zip_name
    with zipfile.ZipFile(release_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(artifact, arcname=artifact.name)
        if README_FILE.exists():
            zf.write(README_FILE, arcname="README.md")

    bin_hash = _sha256_file(release_bin)
    zip_hash = _sha256_file(release_zip)
    checksums_path = RELEASE_DIR / "SHA256SUMS.txt"
    checksums_path.write_text(
        f"{bin_hash}  {release_bin.name}\n{zip_hash}  {release_zip.name}\n",
        encoding="utf-8",
    )

    notes_path = RELEASE_DIR / "RELEASE_NOTES.md"
    notes_path.write_text(
        f"""# {APP_NAME} v{app_version}

## Highlights
- Working **System / Dark / Light** theme switcher with persistent preference and theme-adaptive monochrome action buttons (keeping green Download/FFmpeg and red Cancel buttons)
- Built-in YouTube JS challenge solver (`ejs:github` + Deno/Node) to prevent HTTP 403 blocks
- Optional browser cookies (`Chrome`, `Edge`, `Firefox`, `Brave`, `Opera`, `Vivaldi`, or `cookies.txt`) for sign-in-protected videos
- Download YouTube videos (`Best Available`, `2160p`, `1440p`, `1080p`, `720p`, `480p`, `360p`) in `MP4` or `MKV`, or extract audio-only tracks (`MP3`, `M4A`)
- Playlist detection with individual video selection, real-time progress bar, speed, ETA, and FFmpeg merge status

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


def main() -> None:
    """CLI entry point for building and packaging a release."""
    parser = argparse.ArgumentParser(description="Build and package YouTubeVideoDownloader release artifacts.")
    parser.add_argument(
        "--version",
        help="Optional semantic version (e.g. 1.1.0) to write to src/version.py and README.md before building.",
    )
    args = parser.parse_args()

    version = update_app_version(args.version) if args.version else read_app_version()
    artifact = build_executable()
    release_dir = package_release(artifact, version=version)
    size_mb = artifact.stat().st_size / (1024 * 1024)
    print(f"\nBuild complete: {artifact} ({size_mb:.1f} MB) [v{version}]")
    print(f"Release artifacts staged in: {release_dir}")


if __name__ == "__main__":
    main()
