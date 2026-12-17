"""Stable paths for source and frozen desktop builds."""
import os
import sys
from pathlib import Path

RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
APP_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else RESOURCE_DIR
# Preserve the project's existing backup archive when running from source.
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(APP_DIR))) / "ArtakalanSilici" if getattr(sys, "frozen", False) else APP_DIR
if os.environ.get("ARTAKALAN_DATA_DIR"):
    DATA_DIR = Path(os.environ["ARTAKALAN_DATA_DIR"]).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
