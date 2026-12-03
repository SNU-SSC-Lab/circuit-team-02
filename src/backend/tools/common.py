"""Standard-library helpers. No installation, network, Git writes, or sign-off tools."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

class GateError(RuntimeError):
    pass

def require(condition: bool, message: str) -> None:
    if not condition:
        raise GateError(message)

def check_runtime() -> None:
    require(sys.version_info >= (3, 10), 'Python 3.10+ required')
    require(not sys.flags.optimize, 'Optimized Python (-O/-OO) is not permitted')

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))

def write_json(path: Path, value, *, exclusive: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.is_symlink(), f'Symlink output refused: {path.name}')
    mode = 'x' if exclusive else 'w'
    with path.open(mode, encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write('\n')

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()

def under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False

def ordinary_file(path: Path) -> None:
    require(path.is_file() and not path.is_symlink(), f'Regular file required: {path}')

def verify_hashes(root: Path, files: dict[str, str]) -> None:
    for name, digest in files.items():
        path = root / name
        require(under(path, root), 'Escaping relative path')
        ordinary_file(path)
        require(sha256(path) == digest, f'Input changed: {name}')

def run_command(argv: list[str], cwd: Path, evidence: Path, label: str,
                timeout: int = 900, *, env: dict[str, str] | None = None) -> dict:
    """Capture both streams + real return code; kill only this command's process group."""
    require(bool(argv) and all(isinstance(a, str) for a in argv), 'argv must be a nonempty string list')
    require(timeout > 0, 'Positive timeout required')
    require(label.replace('_', '').replace('-', '').isalnum(), 'Unsafe evidence label')
    evidence.mkdir(parents=True, exist_ok=True)
    out = evidence / (label + '.stdout.txt')
    err = evidence / (label + '.stderr.txt')
    rec = evidence / (label + '.command.json')
    for path in (out, err, rec):
        require(not path.exists() and not path.is_symlink(), f'Evidence exists: {path.name}')
    start = time.monotonic()
    result = {'argv': argv, 'cwd': str(cwd.resolve()), 'started_utc': utc_now(),
              'timeout_seconds': timeout, 'returncode': None, 'status': 'NOT_EXECUTED'}
    process = None
    try:
        with out.open('xb') as stdout, err.open('xb') as stderr:
            try:
                process = subprocess.Popen(argv, cwd=cwd, stdout=stdout, stderr=stderr,
                                           env=env, start_new_session=(os.name == 'posix'))
                result['returncode'] = process.wait(timeout=timeout)
                result['status'] = 'TOOL_EXIT_0_PENDING_REVIEW' if process.returncode == 0 else 'TOOL_FAILED'
            except subprocess.TimeoutExpired:
                result['status'] = 'TIMEOUT'
                if os.name == 'posix':
                    os.killpg(process.pid, signal.SIGTERM)
                else:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if os.name == 'posix':
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                    process.wait()
                result['returncode'] = process.returncode
            except OSError as exc:
                result['status'] = 'TOOL_UNAVAILABLE'
                result['error'] = str(exc)
    finally:
        result['elapsed_seconds'] = round(time.monotonic() - start, 3)
        result['logs'] = {p.name: sha256(p) for p in (out, err) if p.exists()}
        write_json(rec, result)
    return result

def completed(result: dict) -> None:
    require(result['status'] == 'TOOL_EXIT_0_PENDING_REVIEW',
            f"Command failed/incomplete: {result['status']} (rc={result['returncode']})")
