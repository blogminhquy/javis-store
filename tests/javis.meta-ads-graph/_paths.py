"""Paths for the code-pack tests of javis.meta-ads-graph, and server/ of Javis OS on sys.path.

The plugin in this pack runs INSIDE a Javis OS server and imports its modules (mcp_store, oauth_mcp, graph_output). CI clones Javis OS; locally point JAVIS_OS_DIR at your checkout (default: ../javis-os next to this repo).
"""
import os
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True      # a __pycache__ inside the pack would make the zip differ from the folder
os.environ["JAVIS_STATE_DIR"] = tempfile.mkdtemp(prefix="javis-pack-test-")     # never the real one

STORE = Path(__file__).resolve().parents[2]
PACK = STORE / "packs" / "javis.meta-ads-graph"
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
SERVER = ROOT / "server"
if not (SERVER / "graph_output.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))


def zip_of(pack=PACK):
    """The zip the Store serves for this pack: dist/<id>-<version>.zip."""
    version = next(line.split(":", 1)[1].strip() for line in
                   (pack / "javis-pack.yaml").read_text(encoding="utf-8").splitlines() if line.startswith("version:"))
    return STORE / "dist" / f"{pack.name.replace('.', '-')}-{version}.zip"
