"""The chip tests written from the spec alone are the files that their writer last changed. Written by Claude; see
docs/ai-use.md and the top of docs/promises.md.

They were frozen on 2026-12-28, before their first run on the RTL, as the tests of the chip of the tag chip-v1 (ID
byte 0x4D); those files are in the history of main, and their hashes at the top of docs/promises.md. On 2026-12-30
they were changed for the chip with its program memory in macros (ID byte 0x6D), from that chip's spec and without
its RTL, but by a session that had read the RTL of the chip before. The same day test_spec_only_readback.py and the
second model's read-back and fallback were written from the spec text and frozen, before any RTL for them existed.
These are the hashes since then. Whoever changes the files again says so in them and in docs/promises.md and puts
the new hashes here.
"""
import hashlib
from pathlib import Path

import pytest

TEST = Path(__file__).resolve().parents[1] / "test"
FROZEN = {
    "test_spec_only_chip.py": "56879ced1bf4f5bedf8ffa1813a9396cad25227b7568a8891a1a44ffdad2124e",
    "spec_bench.py": "0624f60de23ef241b28c67b08da643636ebef4b33a3193aaed94007c8f68bec7",
    "spec_chip.py": "967e52bb682c325c7133fc4803ba6d2ea40fdf805dace776b768e0511f0f1b9b",
    "spec_dry_run.py": "e61299514848f942636e757b54dc96d2518b41443ce2db083e3d5fdb71e7fd0f",
    "test_spec_only_readback.py": "405109bf6e41fb10a585a1ef53378bd081caab97b8cd25d07e19fe2920eacc76",
}


@pytest.mark.parametrize("name", sorted(FROZEN))
def test_the_file_is_as_it_was_frozen(name):
    data = (TEST / name).read_bytes().replace(b"\r\n", b"\n")          # a checkout may have turned the line ends
    assert hashlib.sha256(data).hexdigest() == FROZEN[name], (
        f"test/{name} is not the file as its writer left it. If the chip's spec has changed, see the top of this "
        "file; if not, take the change back.")


def test_the_tests_are_for_the_chip_with_id_6d():
    assert "\nID = 0x6D\n" in (TEST / "spec_chip.py").read_text()
