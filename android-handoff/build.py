"""Compatibility entry for earlier development commands."""
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    folder = Path(__file__).resolve().parents[1] / "bootloader"
    sys.path.insert(0, str(folder))
    runpy.run_path(str(folder / "build.py"), run_name="__main__")
