# The playground

One page with the chip in it. Verilator and Emscripten compile the files that
info.yaml lists to WebAssembly, and that chip works a plotter, sixteen lights
and a keyboard at the same time. Change a number in a program, type your own,
or zap the memory. Written by Claude; see docs/ai-use.md.

    sudo apt-get install verilator emscripten iverilog
    cd playground && npm ci
    python3 build.py            # dist/index.html, one file, needs no server
    npm test                    # also needs Chrome

| Part | What it is |
|---|---|
| `chip/` | the clock, the other end of the SPI host port, and the switch that makes the memories read noise |
| `web/chip.js` | a host for the chip: everything goes in through its SPI pins |
| `web/asm.js` | `mockingbird/asm.py` in JavaScript |
| `web/toys/` | the gadgets. They see pins and clock edges, nothing else |
| `test/rtl.test.mjs` | the chip in the page against `src/` in Icarus, every output at every clock. `SRC=folder` takes another `src/`, to see whether a fault in it is noticed |
| `test/asm.test.mjs` | `web/asm.js` against `mockingbird/asm.py`, on 20,000 texts |
| `test/bench.test.mjs` | what the page says, each dare too, and the gadgets against the decoders in `mockingbird/` |
| `test/page.test.mjs` | the built page in Chrome, with mouse and keys |

What is not the chip: the gadgets, the sound, and the time. A browser runs the
chip many times slower than 50 MHz, and the page says how slow. The comparison
with `src/` is a test with random inputs and no proof. The noise of a zapped
memory is made up, as in `test/dead_macro`.
