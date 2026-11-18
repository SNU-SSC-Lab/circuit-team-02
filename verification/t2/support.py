"""Capture a local POSIX run and validate the evidence used for a verdict."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

RTL = ("rtl/t2_hamming_core.v", "rtl/t2_top.v")
LEGACY = "tb/tb_t2_top.v"
INPUTS = (*RTL, LEGACY, "Makefile")
LEGACY_TB_HASH = "7db0e2ebcb089ddfdccfc05ea8df26173fb24fb007e4de414bcc42371db16982"
DISPATCH_HASHES = ("6a524d67467dae385ce5e485406cd5d75b872770886d81a8ff17d8c0857d575c",
                   "08e54faba56464989eb358604c20288b8f7fb49567159455b8596c27c58b4727")
HERE = Path(__file__).resolve().parent
ERROR_LINE = re.compile(r"(?mi)^\s*(?:FATAL|CHECK_FAIL|FAIL|ERR(?:OR)?)\b")

class Incomplete(Exception):
    """Incomplete evidence, execution error, or unsupported checker adapter."""

class DutFailure(Exception):
    """Observed violation from a recognized DUT-facing checker."""

def require(condition, message):
    if not condition:
        raise Incomplete(message)

def guard_runtime():
    require(not sys.flags.optimize and os.environ.get("PYTHONOPTIMIZE", "") in ("", "0"),
            "Python optimization is enabled; use an unoptimized interpreter")
    require(os.name == "posix" and sys.version_info >= (3, 10), "Linux Python 3.10+ is required")

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def write_json(path, obj):
    path = Path(path)
    temp = path.with_name(path.name + ".pending")
    with temp.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    temp.replace(path)

def git(repo, *args, binary=False):
    cmd = ["git", "-c", "safe.directory=" + str(repo), "-C", str(repo), *args]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Incomplete("Git checkout identity unavailable") from exc
    require(res.returncode == 0, "Git could not verify " + str(args[0]))
    return res.stdout if binary else res.stdout.decode().strip()

def identity(repo, expected=None, working=False):
    repo = repo.resolve()
    require(repo == Path(git(repo, "rev-parse", "--show-toplevel")).resolve(), "--repo must be the actual checkout root")
    head = git(repo, "rev-parse", "HEAD")
    require(expected is None or expected == head, "target Git OID mismatch")
    sources = {}
    for name in INPUTS:
        file = repo / name
        require(file.is_file() and file.resolve() == file, "missing, symlinked or redirected source " + name)
        obj = git(repo, "rev-parse", head + ":" + name)
        committed = hashlib.sha256(git(repo, "cat-file", "blob", obj, binary=True)).hexdigest()
        actual = sha(file)
        require(working or actual == committed, "target bytes differ from HEAD: " + name)
        sources[name] = dict(absolute=str(file), relative=name, sha256=actual, committed_sha256=committed, git_blob=obj)
    return {"root": str(repo), "oid": head, "sources": sources}

def copy_checked(source, dest, expected):
    require(sha(source) == expected, "source hash mismatch before copy: " + str(source))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reader, dest.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
    require(sha(dest) == expected and sha(source) == expected, "source/copy mismatch: " + str(source))
    return sha(dest)

def capture(work, logs, label, argv, timeout=120):
    directory = logs / label
    directory.mkdir(parents=True, exist_ok=False)
    args = [str(x) for x in argv]
    started = time.monotonic()
    env = dict(os.environ, LC_ALL="C.UTF-8", PYTHONDONTWRITEBYTECODE="1")
    with (directory/"stdout.log").open("xb") as stdout, (directory/"stderr.log").open("xb") as stderr:
        code, reason = None, "EXECUTED"
        try:
            proc = subprocess.Popen(args, cwd=work, env=env, stdout=stdout, stderr=stderr, start_new_session=True)
            try:
                code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                reason = "PROCESS_TIMEOUT"
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=10)
        except OSError as exc:
            reason = "EXEC_ERROR"
            stderr.write(str(exc).encode())
    rec = dict(argv=args, cwd=str(work), timeout_s=timeout, elapsed_s=round(time.monotonic()-started, 3),
               execution=reason, exit_code=code,
               stdout_sha256=sha(directory/"stdout.log"), stderr_sha256=sha(directory/"stderr.log"))
    write_json(directory/"command.json", rec)
    return directory

def streams(directory):
    try:
        rec = json.loads((directory/"command.json").read_text(encoding="utf-8"))
        parts = []
        for name in ("stdout", "stderr"):
            path = directory / (name + ".log")
            require(sha(path) == rec[name+"_sha256"], "log hash mismatch: " + str(path))
            parts.append(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, KeyError, ValueError) as exc:
        raise Incomplete("missing or unreadable command evidence: " + str(directory)) from exc
    require(rec["execution"] == "EXECUTED", rec["execution"] + " in " + directory.name)
    return rec["exit_code"], "\n".join(parts)

def one(text, prefix, pattern):
    lines = [line.strip() for line in text.splitlines() if line.lstrip().startswith(prefix)]
    require(len(lines) == 1, "missing or duplicate marker " + prefix)
    match = re.fullmatch(pattern, lines[0])
    require(match is not None, "malformed marker " + prefix)
    return match

def clean_tool(directory):
    code, text = streams(directory)
    require(code == 0 and not ERROR_LINE.search(text), "tool failed: " + directory.name)
    return text

def pin_result(directory, n, timing):
    code, text = streams(directory)
    failures = re.findall(r"(?m)^CHECK_FAIL (\w+) row=\d+ cycle=\d+.*$", text)
    dut_faults = {"CONTROL_XZ","READY_DURING_OUTPUT","EXTRA_INPUT","DISPATCH_INTERVAL",
                  "RESPONSE_TIMEOUT","UNEXPECTED_OR_EARLY_OUTPUT","VALID_OUTPUT_XZ","DISPATCH_LATENCY",
                  "RESPONSE_OVER_32","RESULT_MISMATCH","NONCONTIGUOUS_OUTPUT","INPUT_READY_TIMEOUT"}
    errors = [line for line in text.splitlines() if ERROR_LINE.match(line)]
    if (code == 1 and len(failures) == 1 and failures[0] in dut_faults and len(errors) == 2
            and errors[0].startswith("CHECK_FAIL ") and errors[1].startswith("FATAL:")
            and errors[1].endswith(": " + failures[0]) and "REVIEW_PASS" not in text):
        raise DutFailure(failures[0])
    require(code == 0 and not ERROR_LINE.search(text), "unclassified pin simulation failure")
    m = one(text, "REVIEW_PASS", r"REVIEW_PASS cases=(\d+) checks=(\d+) inputs=(\d+) outputs=(\d+) max_latency=(\d+)")
    cases, clocks, inputs, outputs, max_latency = map(int, m.groups())
    require(cases == n and n > 0 and clocks > 0 and inputs == 10*n and outputs == 2*n, "pin counts mismatch")
    require(0 <= max_latency <= 32 and (timing != "dispatch" or max_latency == 11), "pin evidence latency mismatch")
    return dict(cases=cases, sampled_clocks=clocks, input_accepts=inputs, output_samples=outputs, max_latency=max_latency)

def known_negative(directory, pattern):
    code, text = streams(directory)
    matches=[line for line in text.splitlines() if re.search(pattern,line)]
    errors=[line for line in text.splitlines() if ERROR_LINE.match(line)]
    require(code == 1 and len(matches)==1, "wrong negative detector: " + directory.name)
    if matches[0].startswith("CHECK_FAIL "):
        reason=matches[0].split()[1]
        require(len(errors)==2 and errors[0]==matches[0] and errors[1].startswith("FATAL:") and errors[1].endswith(": "+reason),"mixed failure reasons")
    else:
        require(errors==matches,"mixed failure reasons")
    require(not re.search(r"(?m)^(?:REVIEW_PASS|RESET_COMPLETED|PASS\b)", text), "contradictory success marker")
    return matches[0]

def compile_tb(work, logs, label, top, tb, image, rtl=RTL, options=()):
    sources = [tb, *rtl]
    directory = capture(work, logs, label, ["iverilog", "-g2012", "-Wall", *options, "-s", top, "-o", image, *sources])
    clean_tool(directory)
    require((work/image).is_file(), "compiler produced no image")
    return {"sources": {p:sha(work/p) for p in sources}, "image":sha(work/image)}
