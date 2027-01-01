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
into the second model, once more from the section's text and before any RTL for it existed. The same day, for the
line unit (opcodes 11 to 13 are RECV, SEND and CRCB and no longer reserved, and registers 1 and 2 of engine 0's second
bank are LINEDIV and LINECFG), four tests of test_spec_only_chip.py and one of test_spec_only_readback.py were
changed, test_spec_only_line.py was written and the unit was put into the second model, from the section's text and
before any RTL for it existed. On 2027-01-01, after the review of that change added three points to the section,
three tests were added to test_spec_only_line.py, again before any RTL for it existed. Also on 2027-01-01 the
proofs of the frame memory amended one sentence of its section and added a point: test_spec_only_frame.py quotes
the sentence as it reads now and has one more test, written when the RTL existed but without reading it, and one
comment of the second model changed. Later that day a review of the proofs corrected the last sentence of that
point: test_spec_only_frame.py quotes what stays of it and has one more test, for a byte that RECORD writes at the
command edge of an RP write, again written without reading the RTL. The same day the line unit got a receiver that
reads both lines where the first one read D+ alone: the second model's bit clock and receiver were written again
from the new sentences, nine tests of test_spec_only_line.py changed with them, and spec_dry_run.py draws two
values more for the model's state at power-up, still before any RTL for the unit existed. These are the hashes
since then. Whoever changes the files again says so in them and in docs/promises.md and puts the new hashes here.
"""
import hashlib
from pathlib import Path

import pytest

TEST = Path(__file__).resolve().parents[1] / "test"
FROZEN = {
    "test_spec_only_chip.py": "7b7243ce4768e4567503dd34ad95c3218953df4eb57adb233a5910a70344ca0c",
    "spec_bench.py": "0624f60de23ef241b28c67b08da643636ebef4b33a3193aaed94007c8f68bec7",
    "spec_chip.py": "9c054e82c13bec8c91994f0e8c06939073bd268236f69320665db2f9ed1cb3cd",
    "spec_dry_run.py": "5f5ebba924e9c07912ae384924c05b180cd0aa07c4162a6f6a38fe178c9cef82",
    "test_spec_only_readback.py": "7a049e47a33e7460376cc04d62f1988bf7bc51677820bd81a516b6a0ac0f572b",
    "test_spec_only_wait.py": "22c7e21564601810da996faf72114dd78227d0b9e4d26c84deeec61ec0d65c9b",
    "test_spec_only_frame.py": "64c2f0ee43fd21fbcea404dfaddacd704f5cb55b53ebb44ebf8fd85a618b7cf5",
    "test_spec_only_line.py": "e1465ac7f5ec485aee06d7cbf83a45884cf983b58695d8b898645284ec04f1e0",
}


@pytest.mark.parametrize("name", sorted(FROZEN))
def test_the_file_is_as_it_was_frozen(name):
    data = (TEST / name).read_bytes().replace(b"\r\n", b"\n")          # a checkout may have turned the line ends
    assert hashlib.sha256(data).hexdigest() == FROZEN[name], (
        f"test/{name} is not the file as its writer left it. If the chip's spec has changed, see the top of this "
        "file; if not, take the change back.")


def test_the_tests_are_for_the_chip_with_id_6d():
    assert "\nID = 0x6D\n" in (TEST / "spec_chip.py").read_text()
