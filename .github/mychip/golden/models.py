"""Independent golden models of the three digital cores (MyChip design guide 2026-10-18, pp. 41-42).

Bytes in, bytes out. Clock, reset and handshake are checked separately by the protocol harness
(harness/). Written as whole-integer arithmetic on purpose, so it differs from the serial RTL.
"""

CORES = {
    # core: (input bytes per job, output bytes per job)
    "census8": (9, 1),
    "match4": (5, 1),
    "ternary8": (10, 2),
}


def check_bytes(xs, size):
    assert len(xs) == size, f"expected {size} bytes, got {len(xs)}"
    assert all(isinstance(x, int) and 0 <= x <= 255 for x in xs), xs


def census8(xs):
    """P, N0..N7 -> C, where C[k] = 1 if N[k] < P (unsigned), N0 is the LSB."""
    check_bytes(xs, 9)
    p = xs[0]
    return [sum((n < p) << k for k, n in enumerate(xs[1:]))]


def match4(xs):
    """L, R0..R3 -> tie<<7 | d<<4 | min_cost; the lowest d wins a tie, tie=1 if 2+ share the minimum."""
    check_bytes(xs, 5)
    left = xs[0]
    costs = [bin(left ^ r).count("1") for r in xs[1:]]
    best = min(costs)
    return [(int(costs.count(best) > 1) << 7) | (costs.index(best) << 4) | best]


def ternary8(xs):
    """W0, W1, a0..a7 -> y[7:0], illegal<<4 | y[11:8]; code 00=0, 01=+1, 10=-1, 11=illegal (term 0)."""
    check_bytes(xs, 10)
    weights = xs[0] | (xs[1] << 8)
    total, illegal = 0, 0
    for i, byte in enumerate(xs[2:]):
        a = byte if byte < 128 else byte - 256
        code = (weights >> (2 * i)) & 3
        if code == 1:
            total += a
        elif code == 2:
            total -= a
        elif code == 3:
            illegal = 1
    assert -1024 <= total <= 1024
    packed = total & 0xFFF
    return [packed & 255, (packed >> 8) | (illegal << 4)]


MODELS = {"census8": census8, "match4": match4, "ternary8": ternary8}


def tx_nibbles(xs):
    """Bytes as they cross the 4-bit pins: low nibble first (0xA9 -> 9, A)."""
    return [n for b in xs for n in (b & 15, b >> 4)]


def rx_bytes(nibbles):
    assert len(nibbles) % 2 == 0
    return [nibbles[i] | (nibbles[i + 1] << 4) for i in range(0, len(nibbles), 2)]


def ternary_value(out):
    """The 12-bit signed result and the illegal flag of a ternary8 output (guide p. 21)."""
    v = ((out[1] & 0x0F) << 8) | out[0]
    return (v - 4096 if v >= 2048 else v), (out[1] >> 4) & 1
