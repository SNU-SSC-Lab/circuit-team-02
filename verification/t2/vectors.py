#!/usr/bin/env python3
"""Independent Python oracle and deterministic, external-pin stimulus.
No RTL source is imported. Does not constitute HDL simulation.
Columns: 40-bit L,R0,R1,R2,R3 / 8-bit expected / 10x4-bit idle-gap counts.
"""
from __future__ import annotations
import itertools
import random

SEED = 0x20261118

def golden(values: tuple[int, ...] | list[int]) -> int:
    if len(values) != 5 or any(type(v) is not int or not 0 <= v <= 255 for v in values):
        raise ValueError('exactly five unsigned bytes are required')
    costs = [(values[0] ^ r).bit_count() for r in values[1:]]
    minimum = min(costs)
    winners = [i for i, c in enumerate(costs) if c == minimum]
    return (int(len(winners) > 1) << 7) | (winners[0] << 4) | minimum

def rotated_mask(cost: int, shift: int) -> int:
    mask = (1 << cost) - 1
    return ((mask << shift) | (mask >> ((8 - shift) % 8))) & 255

def rows(profile: str, seed: int):
    rng = random.Random(seed)
    directed = [
        (0xA9, 0xA8, 0x29, 0xA9, 0xFF),
        (0xA9, 0xAA, 0xA9, 0xAE, 0xA9),
        (0xA9, 0x56, 0x56, 0x56, 0x56),
        (0,0,0,0,0), (0,255,255,255,255),
        (0,0x80,255,255,255), (0,255,255,255,0x80),
        (0,3,3,255,255), (0,255,1,2,4),
        (0,1,1,0,3), (0,1,3,1,0), (255,255,0,255,0),
    ]
    for values in directed:
        yield 'directed', values, 0
    # Same popcount hardware tested with each candidate position distinguished.
    for slot in range(4):
        for mask in range(256):
            left = (mask * 73 + 19) & 255
            candidates = [left ^ 255] * 4
            candidates[slot] = left ^ mask
            yield 'xor_each_slot', (left, *candidates), 0
    for costs in itertools.product(range(9), repeat=4):
        left = rng.randrange(256)
        values = (left, *(left ^ rotated_mask(c, rng.randrange(8)) for c in costs))
        yield 'cost_matrix', values, 0
    if profile == 'full':
        for left in range(256):
            for right in range(256):
                yield 'lr_r0', (left, right, left ^ 255, left ^ 255, left ^ 255), 0
    for _ in range(10000):
        values = tuple(rng.randrange(256) for _ in range(5))
        # Each successful nibble is preceded by a predetermined number of idle cycles.
        # During READY=0 with VALID=1, the driver MUST keep the same value stable.
        gaps = sum((rng.randrange(1, 8) if rng.random() < .30 else 0) << (4*i) for i in range(10))
        yield 'random_stall', values, gaps
