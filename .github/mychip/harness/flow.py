"""The top level of every team repository (contract/flow.toml [layout]). No PDK needed.

The check reads git trees only, so it works on sparse checkouts and downloads no file contents.
What a team keeps under mychip/ (netlists, sign-off reports) is the team's own business.
"""
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOW = tomllib.loads((ROOT / "contract" / "flow.toml").read_text(encoding="utf-8"))


def tree(team_dir):
    """[(blob id, path)] of every file at HEAD, from git trees only (works with sparse checkouts)."""
    run = subprocess.run(["git", "-C", str(team_dir), "ls-tree", "-r", "-z", "HEAD"], capture_output=True)
    if run.returncode != 0:
        return None
    entries = []
    for item in run.stdout.decode("utf-8", "replace").split("\0"):
        if not item:
            continue
        meta, path = item.split("\t", 1)
        mode, kind, oid = meta.split()
        if kind == "blob":
            entries.append((oid, path))
    return entries


def check_layout(team_dir, extra=()):
    """Top-level entries outside contract/flow.toml [layout] (plus the team's layout_extra)."""
    entries = tree(team_dir)
    if entries is None:
        return {"status": "missing", "detail": "not a git checkout"}
    rule = FLOW["layout"]
    top = sorted({path.split("/", 1)[0] for _, path in entries})
    allowed = set(rule["allowed"]) | set(extra)
    problems = [f"not allowed at the top: {name} (move it under src/)" for name in top if name not in allowed]
    problems += [f"missing at the top: {name}" for name in rule["required"] if name not in top]
    if problems and not rule.get("enforce", False):
        return {"status": "pass", "top": top, "notes": problems}
    return {"status": "fail" if problems else "pass", "problems": problems, "top": top}
