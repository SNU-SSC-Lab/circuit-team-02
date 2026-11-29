"""Pin-level conformance of one digital chip with the shared contract (cocotb; any simulator).

The bench is the guide's tester (pp. 7, 43): inputs change at the falling edge, everything is
sampled just before the rising edge, the host holds a nibble and IN_VALID until it is accepted, and
the receiver of OUT never stalls. Checked on every edge, not only at the end of a job:

  * a nibble is accepted only when IN_VALID and IN_READY are both 1 before the rising edge
  * no output before the job's last input nibble; IN_READY = 0 while OUT_VALID = 1
  * the first output nibble within `latency_max_cycles` of the last accepted input nibble
  * exactly 2 x out_bytes output nibbles per job, on consecutive edges, low nibble first
  * no input accepted between the last input nibble and the last output nibble (an eager host
    presents the next job's first nibble early to test this)
  * after RST_N = 0 for `reset_min_cycles`, from any input, compute or output position, the chip
    drops the job and the next job is correct
  * IN_READY and OUT_VALID are never X or Z after reset
  * every result equals the independent golden model (golden/models.py)

Environment: CI_CORE (census8 | match4 | ternary8), CI_TIER (pr | full), CI_SEED, CI_RESULT (JSON).
"""
import json
import os
import random
import tomllib
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from golden.models import MODELS, rx_bytes, tx_nibbles
from golden.vectors import jobs as golden_jobs

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = tomllib.loads((ROOT / "contract" / "interface.toml").read_text(encoding="utf-8"))
WRAPPER = CONTRACT["wrapper"]
CORE = os.environ.get("CI_CORE", "census8")
TIER = os.environ.get("CI_TIER", "pr")
SEED = int(os.environ.get("CI_SEED", "20261120"))
HALF = WRAPPER["clock_period_ns"] / 2
LATENCY = WRAPPER["latency_max_cycles"]
STUCK = 400                    # edges a host waits for IN_READY before calling the chip stuck
MAX_REPORTED = 5               # failures written out per test

RESULTS = {}


class Violation(AssertionError):
    """A broken protocol rule or a wrong result, with the edge it happened on."""


def record(test, **values):
    RESULTS.setdefault(test, {}).update(values)
    path = os.environ.get("CI_RESULT")
    if path:
        Path(path).write_text(json.dumps(RESULTS, indent=2), encoding="utf-8")


class Bench:
    def __init__(self, dut, rng):
        self.dut, self.rng, self.edge = dut, rng, 0
        self.drive = {"RST_N": 1, "IN_VALID": 0, "IN": 0}
        self.max_latency, self.job_cycles = 0, []

    def value(self, name):
        handle = getattr(self.dut, name)
        if not handle.value.is_resolvable:
            raise Violation(f"edge {self.edge}: {name} is X/Z ({handle.value})")
        return int(handle.value)

    async def clock(self):
        """One cycle: apply inputs at the falling edge, sample before the rising edge, rise."""
        dut = self.dut
        dut.CLK.value = 0
        for name, value in self.drive.items():
            getattr(dut, name).value = value
        await Timer(HALF, unit="ns")
        self.edge += 1
        sample = (self.value("IN_READY"), self.value("OUT_VALID"), self.dut.OUT.value)
        dut.CLK.value = 1
        await Timer(HALF, unit="ns")
        return sample

    async def reset(self):
        """RST_N low for reset_min_cycles edges, released at a falling edge, then the restart idle.
        The guide holds reset for 4 edges so a design may synchronize RST_N internally (e.g. two
        flip-flops): OUT_VALID may still be 1 early in the reset and is ignored there (the tester
        discards output during reset), but it must be 0 by the last reset edge and stay 0 after."""
        self.drive.update(RST_N=0, IN_VALID=0)
        dut = self.dut
        cycles = WRAPPER["reset_min_cycles"]
        for i in range(cycles):
            dut.CLK.value = 0
            for name, value in self.drive.items():
                getattr(dut, name).value = value
            await Timer(HALF, unit="ns")
            self.edge += 1
            if i == cycles - 1 and self.value("OUT_VALID"):
                raise Violation(f"edge {self.edge}: OUT_VALID still 1 at the last of {cycles} reset edges")
            dut.CLK.value = 1
            await Timer(HALF, unit="ns")
        self.drive["RST_N"] = 1
        for _ in range(WRAPPER["restart_idle_cycles"]):
            _, out_valid, _ = await self.clock()
            if out_valid:
                raise Violation(f"edge {self.edge}: OUT_VALID = 1 right after reset")

    async def job(self, packet, expected, *, stall=0.0, eager=None, reset_at=None):
        """Send one job and collect its result. `reset_at` = ("in" | "busy" | "out", n) abandons the job
        there with a reset and returns None. Raises Violation on any broken rule."""
        nibbles, want = tx_nibbles(packet), 2 * len(expected)
        sent, out, out_edges = 0, [], []
        start, last_in, waited, holding = self.edge, None, 0, False
        while True:
            if reset_at and ((reset_at[0] == "in" and sent == reset_at[1])
                             or (reset_at[0] == "busy" and last_in is not None and self.edge - last_in == reset_at[1])
                             or (reset_at[0] == "out" and len(out) == reset_at[1] and out)):
                await self.reset()
                return None
            if sent < len(nibbles):
                if holding or self.rng.random() >= stall:
                    self.drive.update(IN_VALID=1, IN=nibbles[sent])
                    holding = True
                else:
                    self.drive.update(IN_VALID=0, IN=self.rng.randrange(16))
            elif eager is not None:
                self.drive.update(IN_VALID=1, IN=eager)   # next job's first nibble, presented early
            else:
                self.drive.update(IN_VALID=0, IN=self.rng.randrange(16))
            ready, out_valid, data = await self.clock()
            valid = self.drive["IN_VALID"]
            if out_valid:
                if sent < len(nibbles):
                    raise Violation(f"edge {self.edge}: OUT_VALID = 1 before the job's last input nibble")
                if ready:
                    raise Violation(f"edge {self.edge}: IN_READY = 1 while OUT_VALID = 1")
                if not data.is_resolvable:
                    raise Violation(f"edge {self.edge}: OUT is X/Z while OUT_VALID = 1")
                if out_edges and out_edges[-1] != self.edge - 1:
                    raise Violation(f"edge {self.edge}: output nibbles are not on consecutive edges")
                if not out:
                    latency = self.edge - last_in
                    self.max_latency = max(self.max_latency, latency)
                    if latency > LATENCY:
                        raise Violation(f"edge {self.edge}: first output {latency} edges after the last input (max {LATENCY})")
                out.append(int(data))
                out_edges.append(self.edge)
            if valid and ready:
                if sent < len(nibbles):
                    sent, holding, waited = sent + 1, False, 0
                    if sent == len(nibbles):
                        last_in = self.edge
                else:
                    raise Violation(f"edge {self.edge}: input accepted before the job's last output nibble")
            elif sent < len(nibbles) and holding:
                waited += 1
                if waited > STUCK:
                    raise Violation(f"edge {self.edge}: IN_READY stayed 0 for {STUCK} edges (nibble {sent})")
            if last_in is not None and not out and self.edge - last_in > LATENCY:
                raise Violation(f"edge {self.edge}: no output within {LATENCY} edges of the last input")
            if len(out) == want:
                break
        self.job_cycles.append(self.edge - start)
        got = rx_bytes(out)
        if got != expected:
            raise Violation(f"result {bytes(got).hex()} != golden {bytes(expected).hex()} for packet {bytes(packet).hex()}")
        return got


async def bench(dut, salt):
    rng = random.Random(f"{SEED}:{CORE}:{salt}")
    b = Bench(dut, rng)
    await b.reset()
    return b


async def run_jobs(b, test, job_list, **kwargs):
    failures = []
    for packet, expected in job_list:
        try:
            await b.job(packet, expected, **kwargs)
        except Violation as exc:
            failures.append(str(exc))
            if len(failures) >= MAX_REPORTED:
                break
            await b.reset()                         # keep going: one bad job must not hide the rest
    record(test, jobs=len(job_list), failures=failures, max_latency=b.max_latency,
           min_job_cycles=min(b.job_cycles, default=None))
    assert not failures, failures[0]


@cocotb.test()
async def ports(dut):
    """The top has exactly the contract's ports, with the contract's widths."""
    problems = []
    for port in WRAPPER["ports"]:
        handle = getattr(dut, port["name"], None)
        if handle is None:
            problems.append(f"missing port {port['name']}")
        elif len(handle) != port["width"]:
            problems.append(f"{port['name']} is {len(handle)} bits, contract says {port['width']}")
    record("ports", failures=problems)
    assert not problems, problems


@cocotb.test()
async def golden_back_to_back(dut):
    """Every job of the tier, host never pauses: results, latency, output length."""
    b = await bench(dut, "b2b")
    await run_jobs(b, "golden_back_to_back", golden_jobs(CORE, TIER, SEED))


@cocotb.test()
async def golden_with_stalls_and_eager_host(dut):
    """Random input gaps, and a host that presents the next nibble while the chip is busy."""
    b = await bench(dut, "stall")
    job_list = golden_jobs(CORE, "pr", SEED + 1)[:400]
    failures = []
    for n, (packet, expected) in enumerate(job_list):
        nxt = tx_nibbles(job_list[n + 1][0])[0] if n + 1 < len(job_list) else None
        try:
            await b.job(packet, expected, stall=0.3, eager=nxt if n % 2 else None)
        except Violation as exc:
            failures.append(str(exc))
            if len(failures) >= MAX_REPORTED:
                break
            await b.reset()
    record("golden_with_stalls_and_eager_host", jobs=len(job_list), failures=failures)
    assert not failures, failures[0]


@cocotb.test()
async def reset_everywhere(dut):
    """Reset at every input nibble, every compute edge and every output nibble; the next job is right."""
    b = await bench(dut, "reset")
    packets = golden_jobs(CORE, "pr", SEED + 2)
    probe, check = packets[0], packets[1]
    points = [("in", k) for k in range(1, len(tx_nibbles(probe[0])))]
    points += [("busy", k) for k in range(0, LATENCY + 1)]
    points += [("out", k) for k in range(1, 2 * len(probe[1]))]
    failures = []
    for point in points:
        try:
            await b.job(*probe, reset_at=point)
            await b.job(*check)
        except Violation as exc:
            failures.append(f"reset at {point}: {exc}")
            if len(failures) >= MAX_REPORTED:
                break
            await b.reset()
    record("reset_everywhere", points=len(points), failures=failures)
    assert not failures, failures[0]


@cocotb.test()
async def direct_feed(dut):
    """Report, not a rule: can another chip's OUT drive this chip's IN with no bridge? Such a source
    cannot hold a nibble, so each byte arrives as two nibbles on consecutive edges, `gap` idle edges
    apart. The smallest gap with no nibble lost is what a sender must guarantee (system.toml)."""
    b = await bench(dut, "feed")
    sample = golden_jobs(CORE, "pr", SEED + 3)[:40]
    found = None
    for gap in range(0, 65):
        await b.reset()
        for _ in range(STUCK):                      # a sending chip only starts once this one is idle
            ready, _, _ = await b.clock()
            if ready:
                break
        lost, wrong = 0, 0
        for packet, expected in sample:
            for byte in packet:
                for nib in (byte & 15, byte >> 4):
                    b.drive.update(IN_VALID=1, IN=nib)
                    ready, _, _ = await b.clock()
                    lost += not ready
                b.drive.update(IN_VALID=0)
                for _ in range(gap):
                    await b.clock()
            got, idle = [], 0
            while len(got) < 2 * len(expected) and idle < 4 * LATENCY:
                _, out_valid, data = await b.clock()
                idle += 1
                if out_valid and data.is_resolvable:
                    got.append(int(data))
            wrong += rx_bytes(got) != expected if len(got) % 2 == 0 else 1
            for _ in range(gap):                    # the sender's next byte comes `gap` edges later too
                await b.clock()
            if lost:
                break
        if not lost and not wrong:
            found = gap
            break
    record("direct_feed", min_gap_cycles=found)
