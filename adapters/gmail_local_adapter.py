"""Compatibility forwarding shim to zhiyimail.adapters.gmail_local_adapter."""
import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from zhiyimail.adapters.gmail_local_adapter import *  # noqa: F401,F403
from zhiyimail.adapters.gmail_local_adapter import main

if __name__ == "__main__":
    raise SystemExit(main())
