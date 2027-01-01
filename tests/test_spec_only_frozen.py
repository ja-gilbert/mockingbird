"""The chip tests written from the spec alone are the files that their writer last changed. Written by Claude; see
docs/ai-use.md and the top of docs/promises.md.

They were frozen on 2026-12-28, before their first run on the RTL, as the tests of the chip of the tag chip-v1 (ID
byte 0x4D); those files are in the history of main, and their hashes at the top of docs/promises.md. On 2026-12-30
they were changed for the chip with its program memory in macros (ID byte 0x6D), from that chip's spec and without
its RTL, but by a session that had read the RTL of the chip before. The same day test_spec_only_readback.py and the
second model's read-back and fallback were written from the spec text and frozen, before any RTL for them existed.
Later that day, for the WAIT with a limit (bit 6 of a WAIT word is no longer ignored), one test of
test_spec_only_chip.py was changed, test_spec_only_wait.py was written and the limit was put into the second model,
again from the section's text and before any RTL for it existed. These are the hashes since then. Whoever changes
the files again says so in them and in docs/promises.md and puts the new hashes here.
"""
import hashlib
from pathlib import Path

import pytest

TEST = Path(__file__).resolve().parents[1] / "test"
FROZEN = {
    "test_spec_only_chip.py": "4612cba4fa6adb4bafef2398d72741e5095f8c9482d9b23c3f55c9cddc1b6b01",
    "spec_bench.py": "0624f60de23ef241b28c67b08da643636ebef4b33a3193aaed94007c8f68bec7",
    "spec_chip.py": "4b8522557796080501557a8c814f64d1100eb145faeb938f6182e88ceae10df9",
    "spec_dry_run.py": "565b654132c056990cfae639f499b4ee3bfa8d62e11d2353b576d6a0d8a71638",
    "test_spec_only_readback.py": "405109bf6e41fb10a585a1ef53378bd081caab97b8cd25d07e19fe2920eacc76",
    "test_spec_only_wait.py": "22c7e21564601810da996faf72114dd78227d0b9e4d26c84deeec61ec0d65c9b",
}


@pytest.mark.parametrize("name", sorted(FROZEN))
def test_the_file_is_as_it_was_frozen(name):
    data = (TEST / name).read_bytes().replace(b"\r\n", b"\n")          # a checkout may have turned the line ends
    assert hashlib.sha256(data).hexdigest() == FROZEN[name], (
        f"test/{name} is not the file as its writer left it. If the chip's spec has changed, see the top of this "
        "file; if not, take the change back.")


def test_the_tests_are_for_the_chip_with_id_6d():
    assert "\nID = 0x6D\n" in (TEST / "spec_chip.py").read_text()
