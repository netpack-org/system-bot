"""Root FastAPI entrypoint for Vercel zero-config deployment."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from enquiry_agent.api.vercel_app import app  # noqa: E402

__all__ = ["app"]
