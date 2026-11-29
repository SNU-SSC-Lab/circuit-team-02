"""Job lists per core: the guide's required tests (pp. 15, 19, 23) plus seeded random jobs.

`tier` "pr" keeps a pull-request run within minutes; "full" adds the exhaustive lists the guide
asks for before sign-off (run on main and on pin bumps).
"""
import random

from .models import MODELS


def census8_jobs(tier, rng):
    jobs = [[100, 90, 100, 110, 80, 130, 70, 140, 60],      # hand example -> A9 (p. 13)
            [100] * 9,                                       # tie -> 00
            [255] + [0] * 8, [0] + [255] * 8,                # extremes -> FF / 00
            [128] + [127] * 8, [127] + [128] * 8]            # signed boundary -> FF / 00
    jobs += [[128] + [127 if (c >> k) & 1 else 129 for k in range(8)] for c in range(256)]  # each bit position
    jobs += [[rng.randrange(256) for _ in range(9)] for _ in range(300 if tier == "pr" else 1000)]
    if tier == "full":                                       # comparator P x N, 65,536 pairs (via N0)
        jobs += [[p, n] + [p] * 7 for p in range(256) for n in range(256)]
    return jobs


def match4_jobs(tier, rng):
    jobs = [[0xA9, 0xA8, 0x29, 0xA9, 0xFF],                 # hand example -> 20 (p. 17)
            [0xA9, 0xAA, 0xA9, 0xAE, 0xA9],                 # two-way tie -> 90
            [0xA9, 0x56, 0x56, 0x56, 0x56],                 # four-way tie at 8 -> 88
            [0xA9, 0xA8, 0xAA, 0xAE, 0xA6],                 # monotone -> 01
            [0xA9, 0xA8, 0xA8, 0xA9, 0xAA],                 # tie released -> 20
            [0x00, 0x80, 0x80, 0x80, 0x80]]                 # XOR=80: last bit counted
    jobs += [[0, x, 0xFF, 0xFF, 0xFF] for x in range(256)]  # popcount of every XOR value
    costs = [(a, b, c, d) for a in range(9) for b in range(9) for c in range(9) for d in range(9)]
    if tier == "pr":
        costs = rng.sample(costs, 400)
    jobs += [[0] + [(1 << c) - 1 for c in cs] for cs in costs]   # WTA: 9^4 = 6,561 cost tuples (p. 19)
    jobs += [[rng.randrange(256) for _ in range(5)] for _ in range(300 if tier == "pr" else 1000)]
    return jobs


def ternary8_jobs(tier, rng):
    def job(ws, xs):
        bits = sum(code << (2 * i) for i, code in enumerate(ws))
        return [bits & 255, bits >> 8] + [x & 255 for x in xs]
    jobs = [[0x61, 0x92, 0x0A, 0xEC, 0x1E, 0x28, 0xCE, 0x3C, 0x46, 0xB0],   # hand example -> DC 00 (p. 21)
            job([2] * 8, [-128] * 8), job([1] * 8, [-128] * 8),              # +1024 / -1024
            job([1] + [0] * 7, [-1] + [0] * 7), job([3] + [0] * 7, [7] + [0] * 7),
            job([1] * 8, [127] * 8), job([1, 2] * 4, [100] * 8)]
    for pos in range(8):                                                      # each term alone, last term too
        for code in (1, 2, 3):
            jobs.append(job([code if i == pos else 0 for i in range(8)], [-128 if i == pos else 0 for i in range(8)]))
    singles = [(a, c) for a in range(256) for c in range(4)]                  # single term: 1,024 (p. 23)
    if tier == "pr":
        singles = rng.sample(singles, 200)
    jobs += [job([c] + [0] * 7, [a - 256 if a > 127 else a] + [0] * 7) for a, c in singles]
    if tier == "full":                                                        # legal weights: 3^8 = 6,561
        for n in range(3 ** 8):
            ws = [(n // 3 ** i) % 3 for i in range(8)]
            jobs.append(job(ws, [-128, 127, -1, 1, 64, -64, 100, -100]))
    jobs += [[rng.randrange(256) for _ in range(10)] for _ in range(300 if tier == "pr" else 10000)]
    return jobs


JOBS = {"census8": census8_jobs, "match4": match4_jobs, "ternary8": ternary8_jobs}


def jobs(core, tier="pr", seed=20261120):
    """Jobs with their expected output bytes: [(input bytes, expected bytes)]."""
    rng = random.Random(seed)
    return [(j, MODELS[core](j)) for j in JOBS[core](tier, rng)]
