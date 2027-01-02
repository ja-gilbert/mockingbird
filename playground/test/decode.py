"""The project's own decoders for what the page's gadgets saw: reads
{"clocks": n, "lights": edges, "midi": edges} on standard input, edges as
[clock, level], and writes the frames and the bytes. Written by Claude; see
docs/ai-use.md."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mockingbird import uart, ws2812  # noqa: E402


def samples(edges, clocks, level):
    out, at = [], 0
    for clock, new in edges:
        out += [level] * (clock - at)
        at, level = clock, new
    return out + [level] * (clocks - at)


seen = json.load(sys.stdin)
json.dump({"lights": ws2812.decode(samples(seen["lights"], seen["clocks"], 0), 50e6),
           "midi": uart.decode(samples(seen["midi"], seen["clocks"], 1), 50_000_000 // 31_250)}, sys.stdout)
