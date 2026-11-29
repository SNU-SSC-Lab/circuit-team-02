"""The golden models reproduce every worked example and table in the guide (pp. 13-23, 41-42)."""
from golden.models import census8, match4, rx_bytes, ternary8, ternary_value, tx_nibbles
from golden.vectors import jobs


def test_census8_examples():
    assert census8([100, 90, 100, 110, 80, 130, 70, 140, 60]) == [0xA9]
    assert census8([0x64, 0x5A, 0x64, 0x6E, 0x50, 0x82, 0x46, 0x8C, 0x3C]) == [0xA9]
    assert census8([100] * 9) == [0x00]
    assert census8([255] + [0] * 8) == [0xFF] and census8([0] + [255] * 8) == [0x00]
    assert census8([128] + [127] * 8) == [0xFF] and census8([127] + [128] * 8) == [0x00]


def test_match4_examples():
    assert match4([0xA9, 0xA8, 0x29, 0xA9, 0xFF]) == [0x20]
    assert match4([0xA9, 0xAA, 0xA9, 0xAE, 0xA9]) == [0x90]
    assert match4([0xA9, 0x56, 0x56, 0x56, 0x56]) == [0x88]
    assert match4([0xA9, 0xA8, 0xAA, 0xAE, 0xA6]) == [0x01]
    assert match4([0xA9, 0xA8, 0xA8, 0xA9, 0xAA]) == [0x20]


def test_ternary8_examples():
    assert ternary8([0x61, 0x92, 0x0A, 0xEC, 0x1E, 0x28, 0xCE, 0x3C, 0x46, 0xB0]) == [0xDC, 0x00]
    assert ternary8([0xAA, 0xAA] + [0x80] * 8) == [0x00, 0x04]
    assert ternary8([0x55, 0x55] + [0x80] * 8) == [0x00, 0x0C]
    assert ternary8([0x01, 0x00, 0xFF] + [0] * 7) == [0xFF, 0x0F]
    assert ternary8([3, 0, 7] + [0] * 7) == [0x00, 0x10]
    assert ternary_value([0x00, 0x04]) == (1024, 0) and ternary_value([0x00, 0x0C]) == (-1024, 0)
    assert ternary_value([0xFF, 0x0F]) == (-1, 0) and ternary_value([0x00, 0x10]) == (0, 1)


def test_pin_order():
    assert tx_nibbles([0xA9]) == [9, 10]
    assert tx_nibbles([0xDC, 0x00]) == [0xC, 0xD, 0, 0]
    assert rx_bytes([9, 10]) == [0xA9]


def test_job_lists_are_well_formed_and_deterministic():
    for core, size in (("census8", 9), ("match4", 5), ("ternary8", 10)):
        first, again = jobs(core, "pr"), jobs(core, "pr")
        assert first == again
        assert all(len(j) == size and all(0 <= b <= 255 for b in j) for j, _ in first)


def test_full_tier_has_the_exhaustive_lists():
    assert len(jobs("census8", "full")) >= 65536
    assert len(jobs("match4", "full")) >= 6561
    assert len(jobs("ternary8", "full")) >= 6561 + 1024
