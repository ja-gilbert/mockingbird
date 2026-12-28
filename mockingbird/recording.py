"""Recordings of real devices: reads a file of the sigrok project (.sr) and
plays its lines at the clock of the chip. Written by Claude for the files in
tests/recordings; see docs/ai-use.md.

A .sr file is a zip (https://sigrok.org/wiki/File_format:Sigrok/v2). Its file
"metadata" has the sample rate, the bytes in a sample and a name for each
channel; the samples are in logic-1-1, logic-1-2 and so on, in older files all
in logic-1. That channel N, probeN in metadata, is bit N - 1 of a sample is not
on that page. It is how sigrok-cli reads these files: tests/test_recording.py
compares every change.

Nothing here knows a protocol."""
import re
import zipfile
from dataclasses import dataclass

CLOCK = 50_000_000                      # of the chip, in Hz
UNITS = {"Hz": 1, "kHz": 10**3, "MHz": 10**6, "GHz": 10**9}


@dataclass
class Recording:
    rate: int           # samples a second
    samples: int
    lines: dict         # name of a channel: (its level in sample 0, the samples at which it changes)


def read(path, *names):
    """These channels of a .sr file -> Recording"""
    with zipfile.ZipFile(path) as file:
        text = file.read("metadata").decode()
        about = {key.strip(): value.strip() for key, _, value in (line.partition("=") for line in text.splitlines())}
        parts = [name for name in file.namelist() if re.fullmatch(rf"{about['capturefile']}(-\d+)?", name)]
        data = b"".join(file.read(name) for name in sorted(parts, key=lambda name: int(name.split("-")[-1])))
    number, unit = about["samplerate"].split()
    size, lines = int(about["unitsize"]), {}
    for name in names:
        (probe,) = [key for key, value in about.items() if key.startswith("probe") and value == name]
        byte, bit = divmod(int(probe[5:]) - 1, 8)
        line = data[byte::size].translate(bytes(value >> bit & 1 for value in range(256)))
        lines[name] = line[0], [run.start() for run in re.finditer(rb"\x00+|\x01+", line)][1:]
    return Recording(round(float(number) * UNITS[unit]), len(data) // size, lines)


def play(recording, *names, pause, clock=CLOCK):
    """These lines with a level for every clock -> a list for each. A change
    at a sample comes at the first clock that is not before it, so less than
    a clock late. Where all of these lines are high for more than pause
    clocks, that time is cut to pause clocks: between two frames nothing
    happens, and a recording is mostly that."""
    level = [recording.lines[name][0] for name in names]
    changes = sorted((sample, k) for k, name in enumerate(names) for sample in recording.lines[name][1])
    out, last = [[] for _ in names], 0
    for sample, k in [*changes, (recording.samples, None)]:
        now = -(-sample * clock // recording.rate)
        clocks = min(now - last, pause) if all(level) else now - last
        for line, value in zip(out, level):
            line += [value] * clocks
        last = now
        if k is not None:
            level[k] ^= 1
    return out
