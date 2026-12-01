#!/usr/bin/env python3
"""Thin wrapper so the skill can be called as `python3 scripts/parse.py run ...`.

It only adds the skill's own directory to sys.path, so the package works both
from /skills/weekly-skill and from a checkout.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdfparse.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
