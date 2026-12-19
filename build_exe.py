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


def build_executable(onefile: bool = True) -> Path:
    """Run PyInstaller to produce either a standalone --onefile EXE or fast --onedir bundle."""
    ico_path = ensure_ico_icon()
    data_sep = ";" if os.name == "nt" else ":"
    mode_flag = "--onefile" if onefile else "--onedir"
    dist_dir = ROOT_DIR / "dist" if onefile else ROOT_DIR / "build" / "onedir"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        mode_flag,
        "--windowed",
        "--name",
        APP_NAME,
        "--icon",
        str(ico_path),
        "--distpath",
        str(dist_dir),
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
    output_path = dist_dir / exe_name if onefile else dist_dir / APP_NAME
    if not output_path.exists():
        raise FileNotFoundError(f"Expected build output was not created: {output_path}")
    return output_path


def find_iscc() -> Path | None:
    """Locate Inno Setup 6 CLI compiler (ISCC.exe) on Windows."""
    from_path = shutil.which("iscc") or shutil.which("ISCC")
    if from_path:
        return Path(from_path)

    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def build_installer(onedir_path: Path, version: str) -> Path | None:
    """Compile the Windows Setup.exe installer via Inno Setup if available."""
    if os.name != "nt":
        return None

    iscc = find_iscc()
    iss_path = ROOT_DIR / "installer.iss"
    if not iscc or not iss_path.exists():
        return None

    ico_path = ensure_ico_icon()
    base_name = f"{APP_NAME}-v{version}-win64-Setup"
    cmd = [
        str(iscc),
        f"/DMyAppVersion={version}",
        f"/DSourceDir={onedir_path}",
        f"/DOutputDir={RELEASE_DIR}",
        f"/DOutputBaseFilename={base_name}",
        f"/DIconFile={ico_path}",
        str(iss_path),
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT_DIR), check=True)

    installer_path = RELEASE_DIR / f"{base_name}.exe"
    return installer_path if installer_path.is_file() else None


def _sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest for a release artifact."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def package_release(
    portable_artifact: Path,
    version: str | None = None,
    onedir_artifact: Path | None = None,
) -> Path:
    """Populate release/ with Windows installer, portable binary, zip, checksums, and notes."""
    app_version = version or read_app_version()
    if RELEASE_DIR.exists():
        for existing in RELEASE_DIR.iterdir():
            if existing.is_file():
                existing.unlink()
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    platform_tag = "win64" if os.name == "nt" else platform.system().lower()
    ext = ".exe" if os.name == "nt" else ""

    release_files: list[tuple[Path, str]] = []

    if onedir_artifact is not None:
        installer_path = build_installer(onedir_artifact, app_version)
        if installer_path is not None:
            release_files.append(
                (installer_path, "Windows Installer (installs Start Menu & Desktop app shortcuts + uninstaller)")
            )

    versioned_name = f"{APP_NAME}-v{app_version}-{platform_tag}{ext}"
    release_bin = RELEASE_DIR / versioned_name
    shutil.copy2(portable_artifact, release_bin)
    release_files.append((release_bin, "Portable standalone executable (no installation required)"))

    zip_name = f"{APP_NAME}-v{app_version}-{platform_tag}.zip"
    release_zip = RELEASE_DIR / zip_name
    with zipfile.ZipFile(release_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(portable_artifact, arcname=portable_artifact.name)
        if README_FILE.exists():
            zf.write(README_FILE, arcname="README.md")
    release_files.append((release_zip, "Portable ZIP archive (executable + README)"))

    checksum_lines = [f"{_sha256_file(path)}  {path.name}" for path, _desc in release_files]
    checksums_path = RELEASE_DIR / "SHA256SUMS.txt"
    checksums_path.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")

    asset_bullets = "\n".join(f"- `{path.name}` — {desc}" for path, desc in release_files)
    notes_path = RELEASE_DIR / "RELEASE_NOTES.md"
    notes_path.write_text(
        f"""# {APP_NAME} v{app_version}

## Highlights
- Windows **Setup Installer** (`*-Setup.exe`): installs cleanly into your system with Start Menu & Desktop shortcuts, fast startup, and Windows Apps & Features uninstaller
- Working **System / Dark / Light** theme switcher with persistent preference and theme-adaptive monochrome action buttons (keeping green Download/FFmpeg and red Cancel buttons)
- Built-in YouTube JS challenge solver (`ejs:github` + Deno/Node) to prevent HTTP 403 blocks
- Optional browser cookies (`Chrome`, `Edge`, `Firefox`, `Brave`, `Opera`, `Vivaldi`, or `cookies.txt`) for sign-in-protected videos
- Download YouTube videos (`Best Available`, `2160p`, `1440p`, `1080p`, `720p`, `480p`, `360p`) in `MP4` or `MKV`, or extract audio-only tracks (`MP3`, `M4A`)
- Playlist detection with individual video selection, real-time progress bar, speed, ETA, and FFmpeg merge status

## Assets
{asset_bullets}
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
    portable_artifact = build_executable(onefile=True)
    onedir_artifact = build_executable(onefile=False) if (os.name == "nt" and find_iscc()) else None
    release_dir = package_release(portable_artifact, version=version, onedir_artifact=onedir_artifact)
    size_mb = portable_artifact.stat().st_size / (1024 * 1024)
    print(f"\nBuild complete: {portable_artifact} ({size_mb:.1f} MB) [v{version}]")
    print(f"Release artifacts staged in: {release_dir}")


if __name__ == "__main__":
    main()
