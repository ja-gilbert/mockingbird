"""The chip tests written from the spec alone are the files that their writer last changed. Written by Claude; see
docs/ai-use.md and the top of docs/promises.md.

They were frozen on 2026-12-28, before their first run on the RTL, as the tests of the chip of the tag chip-v1 (ID
byte 0x4D); those files are in the history of main, and their hashes at the top of docs/promises.md. On 2026-12-30
they were changed for the chip with its program memory in macros (ID byte 0x6D), from that chip's spec and without
its RTL, but by a session that had read the RTL of the chip before. The same day test_spec_only_readback.py and the
second model's read-back and fallback were written from the spec text and frozen, before any RTL for them existed.
Later that day, for the WAIT with a limit (bit 6 of a WAIT word is no longer ignored), one test of
test_spec_only_chip.py was changed, test_spec_only_wait.py was written and the limit was put into the second model,
again from the section's text and before any RTL for it existed. On 2026-12-31, for the frame memory (host command
7 is the MEM frame and no longer ignored), one test of test_spec_only_chip.py and one line each of its random run
and of that of test_spec_only_readback.py were changed, test_spec_only_frame.py was written and the memory was put
into the second model, once more from the section's text and before any RTL for it existed. On 2027-01-01 the
proofs of the frame memory amended one sentence of its section and added a point: test_spec_only_frame.py quotes
the sentence as it reads now and has one more test, written when the RTL existed but without reading it, and one
comment of the second model changed. Later that day a review of the proofs corrected the last sentence of that
point: test_spec_only_frame.py quotes what stays of it and has one more test, for a byte that RECORD writes at the
command edge of an RP write, again written without reading the RTL. Then the chip was to change in those two
corners (nothing is written while a loop begins right behind WP, and an RP write can count from WP):
test_spec_only_frame.py and the second model follow the section as it reads for that change, and were frozen before
the RTL of it was written; a scratch chip of it existed, which their writer had not opened. These are the hashes
since then. Whoever changes the files again says so in them and in docs/promises.md and puts the new hashes here.
"""
import hashlib
from pathlib import Path

import pytest

TEST = Path(__file__).resolve().parents[1] / "test"
FROZEN = {
    "test_spec_only_chip.py": "48cf59972bf86206058674973676b889275d1aa9bdfa5a433b89d88285e2e44d",
    "spec_bench.py": "0624f60de23ef241b28c67b08da643636ebef4b33a3193aaed94007c8f68bec7",
    "spec_chip.py": "04406c5e131dbddf99d8b98d5f4bcc1a18bdc93e8d955cc727a7eab70494c156",
    "spec_dry_run.py": "c9bb287aad7a17700e0f92ed949c2f638a9736d4bfb6ca6d836f09ded094e805",
    "test_spec_only_readback.py": "d7c89d8005f1b1aea07e87668f27b3d9e8d033cf87a2bcd66ba19f778e15d9fd",
    "test_spec_only_wait.py": "22c7e21564601810da996faf72114dd78227d0b9e4d26c84deeec61ec0d65c9b",
    "test_spec_only_frame.py": "7881a7d51fe8dfd538a746e372fd1bbe89bc517b06b7cc2f75b5cd673e61ed76",
}


@pytest.mark.parametrize("name", sorted(FROZEN))
def test_the_file_is_as_it_was_frozen(name):
    data = (TEST / name).read_bytes().replace(b"\r\n", b"\n")          # a checkout may have turned the line ends
    assert hashlib.sha256(data).hexdigest() == FROZEN[name], (
        f"test/{name} is not the file as its writer left it. If the chip's spec has changed, see the top of this "
        "file; if not, take the change back.")


def test_the_tests_are_for_the_chip_with_id_6d():
    assert "\nID = 0x6D\n" in (TEST / "spec_chip.py").read_text()
