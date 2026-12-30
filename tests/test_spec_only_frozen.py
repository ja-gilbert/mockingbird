"""The chip tests written from the spec alone are the files that were frozen on 2026-12-28, before their first run
on the RTL. Written by Claude; see docs/ai-use.md and the top of docs/promises.md.

They are the tests of the chip of the tag chip-v1, whose ID byte is 0x4D. A later chip whose spec differs needs
changed tests. Whoever changes them says so in the files and in docs/promises.md and puts the new hashes here: from
then on they are no longer the reading of someone who had not seen the RTL.
"""
import hashlib
from pathlib import Path

import pytest

TEST = Path(__file__).resolve().parents[1] / "test"
FROZEN = {
    "test_spec_only_chip.py": "2a41baa01b48b90522bb338c5ec639e0053739e8887cd58ef7b718a24193aae8",
    "spec_bench.py": "68828551d26ca4420bd8e3ccb9d12c742cac58a9e15ce9300e0e590df2f8044d",
    "spec_chip.py": "8be9b534a69d08a36c67481c63ffdcdc3950f36a08a16688d198d05b0389ae9e",
    "spec_dry_run.py": "b29c9165107ab1fa2aaa1247a8a642f3d596fe4357656cd750ba718305c04f3c",
}


@pytest.mark.parametrize("name", sorted(FROZEN))
def test_the_file_is_as_it_was_frozen(name):
    data = (TEST / name).read_bytes().replace(b"\r\n", b"\n")          # a checkout may have turned the line ends
    assert hashlib.sha256(data).hexdigest() == FROZEN[name], (
        f"test/{name} is not the file that was frozen before the first run on the RTL. If the chip's spec has "
        "changed, see the top of this file; if not, take the change back.")


def test_the_frozen_tests_are_for_the_chip_with_id_4d():
    assert "\nID = 0x4D\n" in (TEST / "spec_chip.py").read_text()
