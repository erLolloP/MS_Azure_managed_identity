"""Root entrypoint for Azure Functions trigger discovery.

Loads the real FunctionApp from `Codice/function_app.py` without requiring
`Codice` to be a Python package.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CODICE_DIR = BASE_DIR / "Codice"
TARGET_FILE = CODICE_DIR / "function_app.py"

# Ensure `from utils import ...` inside Codice/function_app.py resolves to Codice/utils.py.
sys.path.insert(0, str(CODICE_DIR))

spec = importlib.util.spec_from_file_location("codice_function_app", TARGET_FILE)
if spec is None or spec.loader is None:
    raise RuntimeError(f"Unable to load Azure Functions app from {TARGET_FILE}")

module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

app = module.app
