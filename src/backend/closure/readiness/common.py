"""Read-only evidence helpers. No implicit approval, symlink escape, or JSON coercion."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from typing import Any


def sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def load_json(path: Path) -> Any:
    def invalid(value: str) -> None:
        raise ValueError('Non-finite JSON number: ' + value)
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique,
                      parse_constant=invalid)


def write_new(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def integer(value: Any, name: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f'{name} must be an integer >= {minimum}')
    return value


def real_path(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not name or '\\' in name or ':' in name:
        raise ValueError('Invalid relative path')
    part = Path(name)
    if part.is_absolute() or any(p in ('..', '.') for p in part.parts):
        raise ValueError('Unsafe path: ' + name)
    root = root.resolve(strict=True)
    target = root / part
    cur = root
    for bit in part.parts:
        cur = cur / bit
        if cur.is_symlink():
            raise ValueError('Symlink not allowed: ' + name)
    if not target.is_file() or not target.resolve().is_relative_to(root):
        raise ValueError('Missing/outside file: ' + name)
    return target
