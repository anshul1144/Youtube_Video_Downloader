"""Application entry point for YouTube Video Downloader."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure src/ is importable regardless of working directory or PyInstaller bundling
_SRC_DIR = str(Path(__file__).resolve().parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ui import run_app  # noqa: E402


def main() -> None:
    """Start the desktop application."""
    run_app()


if __name__ == "__main__":
    main()
