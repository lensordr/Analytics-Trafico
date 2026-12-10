r"""Copy the Excel Maestro pages from the shared OneDrive folder (desktop version) to static/maestro (online /maestro/).

The OneDrive copy (MalcomTrans/app) is the original: change it there, run this, test, then commit and push.
Usage:  .venv\Scripts\python.exe scripts\sync_maestro.py ["<path to MalcomTrans\app>"]
config.js (with the database token) is never copied.
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "OneDrive - WorkitOut SCP" / "MalcomTrans" / "app"
FILES = ("index.html", "app.js", "styles.css", "manifest.webmanifest")


def main():
    target = ROOT / "static" / "maestro"
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(SOURCE / name, target / name)
        print("copied", name)


if __name__ == "__main__":
    main()
