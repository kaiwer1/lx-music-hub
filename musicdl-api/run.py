"""Zero-build container bootstrapper for musicdl-lx-api on NAS / UGOS."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys

VENV_DIR = Path("/opt/venv")
APP_DIR = Path("/app")
REQ_FILE = APP_DIR / "requirements.txt"
STAMP_FILE = VENV_DIR / ".req_hash"
FALLBACK_PIP_INDEX = "https://pypi.org/simple"


def _log(msg: str) -> None:
    print(f"[musicdl-lx-api] {msg}", flush=True)


def _is_truthy(val: str | None) -> bool:
    return (val or "").strip().lower() in {"1", "true", "yes", "on"}


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_pip(pip_bin: Path, index_url: str, upgrade: bool) -> int:
    cmd = [
        str(pip_bin),
        "install",
        "--no-cache-dir",
        "-i",
        index_url,
    ]
    if upgrade:
        cmd.append("--upgrade")
    cmd.extend(["-r", str(REQ_FILE)])
    return subprocess.call(cmd)


def main() -> None:
    if not REQ_FILE.is_file():
        _log(f"ERROR: requirements file not found at {REQ_FILE}")
        sys.exit(1)

    pip_index = os.getenv("PIP_INDEX_URL", "https://pypi.tuna.tsinghua.edu.cn/simple").strip()
    upgrade_musicdl = _is_truthy(os.getenv("UPGRADE_MUSICDL"))

    pip_bin = VENV_DIR / "bin" / "pip"
    uvicorn_bin = VENV_DIR / "bin" / "uvicorn"

    req_hash = _file_sha256(REQ_FILE)
    existing_hash = STAMP_FILE.read_text(encoding="utf-8").strip() if STAMP_FILE.is_file() else ""

    need_install = (not uvicorn_bin.exists()) or (existing_hash != req_hash) or upgrade_musicdl

    if need_install:
        if not pip_bin.exists():
            _log(f"Initializing Python virtualenv in {VENV_DIR} (first boot takes ~1-2 min)...")
            subprocess.check_call([sys.executable, "-m", "venv", str(VENV_DIR)])

        _log(f"Installing/updating dependencies from {pip_index} (upgrade={upgrade_musicdl})...")
        rc = _run_pip(pip_bin, pip_index, upgrade=upgrade_musicdl)
        if rc != 0 and pip_index != FALLBACK_PIP_INDEX:
            _log(f"Mirror {pip_index} failed (exit={rc}), retrying with {FALLBACK_PIP_INDEX}...")
            rc = _run_pip(pip_bin, FALLBACK_PIP_INDEX, upgrade=upgrade_musicdl)

        if rc != 0:
            _log(f"ERROR: pip install failed with exit code {rc}")
            sys.exit(rc)

        STAMP_FILE.write_text(req_hash, encoding="utf-8")
        _log("Dependencies ready.")
    else:
        _log("Using cached virtualenv dependencies.")

    os.chdir(APP_DIR)
    _log("Starting uvicorn on 0.0.0.0:9528...")
    os.execv(
        str(uvicorn_bin),
        [str(uvicorn_bin), "app.main:app", "--host", "0.0.0.0", "--port", "9528"],
    )


if __name__ == "__main__":
    main()
