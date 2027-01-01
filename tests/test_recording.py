"""Checks for mockingbird/recording.py and for the files in tests/recordings.
The reader and these tests were written by Claude (docs/ai-use.md); the files
were not made here, see tests/recordings/README.md.

The reader is checked on a file written out by hand, and where sigrok-cli is
installed on every recording: sigrok's own export of the file has to have the
same changes on the same lines at the same samples. The export is a VCD file,
but for a recording that names other channels than its first ones, which
sigrok-cli 0.7.2 writes out wrong as VCD; for such a file it is sigrok-cli's
output of one character for each sample.

Run alone:   python -m pytest tests/test_recording.py -q
"""
import hashlib
import re
import shutil
import subprocess
import zipfile
from fractions import Fraction
from pathlib import Path

import pytest

from mockingbird import recording

FOLDER = Path(__file__).resolve().parent / "recordings"
FILES = sorted(FOLDER.glob("*.sr"))
SIGROK = shutil.which("sigrok-cli")


def test_a_file_by_hand(tmp_path):
    """Twelve samples at 20 MHz, two bytes each, in parts of one sample, so
    that logic-1-10 has to come after logic-1-9. Channel 2 is bit 1 of the
    first byte and channel 11 bit 2 of the second; the other bits are noise
    that must not show. At 50 MHz a sample is two and a half clocks."""
    first, second = "111100001111", "110000111111"
    samples = [bytes([0xA5 & ~2 | int(a) << 1, 0x52 & ~4 | int(b) << 2]) for a, b in zip(first, second)]
    path = tmp_path / "hand.sr"
    with zipfile.ZipFile(path, "w") as file:
        file.writestr("version", "2")
        file.writestr("metadata", "[global]\nsigrok version=0.5.0\n\n[device 1]\ncapturefile=logic-1\ntotal probes=16\n"
                                  "samplerate=20 MHz\ntotal analog=0\nprobe1=D0\nprobe2=One\nprobe11=Two\nunitsize=2\n")
        for n, sample in enumerate(samples, 1):
            file.writestr(f"logic-1-{n}", sample)
    r = recording.read(path, "One", "Two")
    assert r == recording.Recording(20_000_000, 12, {"One": (1, [4, 8]), "Two": (1, [2, 6])})
    # samples 2, 4, 6, 8 and the end at 12 are at 5, 10, 15, 20 and 30 clocks
    one, two = recording.play(r, "One", "Two", pause=100)
    assert (one, two) == ([1] * 10 + [0] * 10 + [1] * 10, [1] * 5 + [0] * 10 + [1] * 15)
    # both are high in the first 5 and the last 10 clocks: these times are cut, no other is
    assert recording.play(r, "One", "Two", pause=3) == [[1] * 8 + [0] * 10 + [1] * 3, [1] * 3 + [0] * 10 + [1] * 8]
    # at 24 MHz sample 2 is at 4.17 clocks, 4 at 8.33, 6 at 12.5, 8 at 16.67 and 12 at 25: each at the next whole clock
    r.rate = 24_000_000
    assert recording.play(r, "Two", "One", pause=100) == [[1] * 5 + [0] * 8 + [1] * 12, [1] * 9 + [0] * 8 + [1] * 8]
    # an older file: the samples in one part, and a rate that is no whole number of MHz
    with zipfile.ZipFile(path, "w") as file:
        file.writestr("metadata", "[device 1]\ncapturefile=logic-1\nsamplerate=2.4 MHz\nprobe2=One\nprobe11=Two\nunitsize=2\n")
        file.writestr("logic-1", b"".join(samples))
    assert recording.read(path, "One", "Two") == recording.Recording(2_400_000, 12, {"One": (1, [4, 8]), "Two": (1, [2, 6])})


def test_the_files_are_the_ones_the_readme_names():
    """tests/recordings/README.md says where each file comes from, with its
    size and its hash, so a file that is changed or added without a word
    there fails here."""
    rows = re.findall(r"^\| (\S+\.sr) \| (\d+) \| ([0-9a-f]{64}) \|$", (FOLDER / "README.md").read_text(), re.M)
    assert [(p.name, str(p.stat().st_size), hashlib.sha256(p.read_bytes()).hexdigest()) for p in FILES] == sorted(rows)
    assert rows, "no row of the table is read"


def sigrok(path, out, form):
    said = subprocess.run([SIGROK, "-i", str(path), "-O", form, "-o", str(out)], capture_output=True, text=True, timeout=60)
    assert said.stderr == ""
    return out.read_text()


def as_vcd(path, out):
    """({channel: [(time, level)]}, the times in a second) of sigrok-cli's VCD export."""
    text = sigrok(path, out, "vcd")
    number, unit = re.search(r"\$timescale (\d+) (\w+) \$end", text).groups()
    names = dict(re.findall(r"\$var wire 1 (\S+) (.+) \$end", text))
    seen = {name: [] for name in names.values()}
    for time, changes in re.findall(r"^#(\d+)((?: [01]\S+)*)$", text, re.M):
        for value, sign in re.findall(r"([01])(\S+)", changes):
            line = seen[names[sign]]
            if not line or line[-1][1] != int(value):
                line.append((int(time), int(value)))
    return seen, {"ms": 10**3, "us": 10**6, "ns": 10**9, "ps": 10**12}[unit] // int(number)


def as_bits(path, out):
    """({channel: [(sample, level)]}, the samples in a second) of sigrok-cli's output "bits": a line like
    "Acquisition with 1/8 channels at 1 MHz", then lines like "CEC:11110000 00001111", 64 samples of one channel on
    each."""
    text, levels = sigrok(path, out, "bits"), {}
    number, unit = re.search(r"^Acquisition with \S+ channels at (\S+) (\w+)$", text, re.M).groups()
    rate = Fraction(number) * {"Hz": 1, "kHz": 10**3, "MHz": 10**6, "GHz": 10**9}[unit]
    assert rate.denominator == 1
    for name, line in re.findall(r"^(.+):([01 ]+)$", text, re.M):
        levels.setdefault(name, []).append(line.replace(" ", ""))
    seen = {}
    for name, parts in levels.items():
        line = "".join(parts)
        seen[name] = [(run.start(), int(run[0][0])) for run in re.finditer(r"0+|1+", line)]
    return seen, int(rate)


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_the_second_export_is_read_like_the_first(tmp_path):
    """On a recording that names all eight channels, which sigrok-cli writes out right both ways, both give the same
    levels and the same sample rate. The two lines with the most have 5,864 levels and 606, one after the other."""
    path = FOLDER / "ftdi_openocd_init.sr"
    vcd, second = as_vcd(path, tmp_path / "out.vcd")
    bits, said = as_bits(path, tmp_path / "out.txt")
    rate = recording.read(path).rate
    assert said == rate == 4_000_000
    assert second % rate == 0 and len(bits) == 8 and sorted(len(line) for line in bits.values())[-2:] == [606, 5864]
    assert {name: [(time * rate // second, level) for time, level in line] for name, line in vcd.items()} == bits


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
@pytest.mark.parametrize("path", FILES, ids=lambda path: path.stem)
def test_sigrok_exports_the_same_changes(path, tmp_path):
    """sigrok-cli writes the file out, and every change on every line is where read() has it. A file that names
    channels 1 to N is written out as VCD. One that names others, as the recordings of the CEC wire do with
    channel 4 alone, is written out as bits: in the VCD that sigrok-cli 0.7.2 with libsigrok 0.5.2 makes of such
    a file the wire never changes, while its own decoder reads the messages on it. Bits have no times, only a
    place in the row, so there the sample rate that sigrok-cli prints above them is compared with read()'s."""
    with zipfile.ZipFile(path) as file:
        named = sorted(int(n) for n in re.findall(r"^probe(\d+)\s*=", file.read("metadata").decode(), re.M))
    in_order = named == list(range(1, len(named) + 1))
    seen, second = as_vcd(path, tmp_path / "out.vcd") if in_order else as_bits(path, tmp_path / "out.txt")
    r = recording.read(path, *seen)
    assert in_order or second == r.rate, f"sigrok says {second} samples a second and read() {r.rate}"
    ours = {name: [(round(sample * second / r.rate), first ^ (k & 1)) for k, sample in enumerate([0, *samples])]
            for name, (first, samples) in r.lines.items()}
    assert max(len(line) for line in ours.values()) > 1, "nothing changes in this file"
    for name in ours:
        assert seen[name] == ours[name], f"{name}: sigrok has {len(seen[name])} levels and read() {len(ours[name])}"
