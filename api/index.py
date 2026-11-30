"""Vercel serverless entrypoint exposing the stateless Enquiry Agent API."""

import sys
from pathlib import Path

# Ensure src/ is importable on Vercel
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from enquiry_agent.api.vercel_app import app  # noqa: E402

__all__ = ["app"]
