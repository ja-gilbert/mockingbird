# Host driver

Written by Claude Code, as were the files it describes; see docs/ai-use.md.
This page is about the host software for a PC: `mockingbird/host.py`, the
driver, and `mockingbird/board.py`, the steps for the Arty A7 board of
`docs/arty-brief.md`. State on 2027-01-01: both have run against a model of
the bridge and the chip (`tests/test_host.py`), and docs/decisions.md
records no run on a board yet.

## What a host does

The chip does nothing until a host programs it, through one SPI port: mode
0, 24 bits a frame. A frame names a command, one of the four engines, a
register and 16 bits of data, and the chip answers it with three bytes: its
ID `0x6D`, the status byte of that engine and the head of its RX FIFO. A
host resets the chip, writes a program into an engine's 256 words (PROG),
sets its config registers (CFG, and CFG2 for the second bank) and RUN, then
pushes bytes into the engine's TX FIFO and pops bytes from its RX FIFO. The
status byte of the same frame says whether a PUSH was accepted (TX_FULL is
0) and whether a POP gave a byte (RX_VALID is 1). A PEEK frame reads the
program memory back, and its reply has a word of the memory where the
others have status and head. The rest is in `docs/isa-v0.md` ("Host port"),
with the changes of version 1 in `docs/isa-v1.md`. The chip with 64 words
that came before this one answers with the ID `0x4D`.

## The serial bridge

On the Arty the PC is the host. The FPGA holds a bridge from the board's USB
serial port, at 1,000,000 baud 8N1, to the chip's host port
(`docs/arty-brief.md`, "The bridge"):

- A command is the three bytes of one frame, most significant first. The
  reply is the three bytes the chip answered. `60 00 55` pushes `0x55` to
  engine 0 and, after a reset, is answered `6D 10 00`.
- The PC may send up to 64 commands in a row before it reads the replies.
- A break, the line low for 1 ms or more, resets the chip and the bridge
  and sends nothing. From 100 us after it a command gets its reply.
- The bridge is the host only while the switches sw[0] and sw[3] are down.

## On a PC

The driver needs Python 3 and, for the serial port only, pyserial
(`pip install pyserial`). Run everything from the repository's root. The
port's name is `COM5` or another number on Windows and `/dev/ttyUSB1` or
another number on Linux. The board's USB chip carries JTAG and the serial
port, so it can show up as two ports: take the one on which `identify`
answers. `open_serial` opens it at 1,000,000 baud, 8N1.

```python
from mockingbird import asm
from mockingbird.host import Host, SerialLink, open_serial

host = Host(SerialLink(open_serial("/dev/ttyUSB1")))    # or "COM5"
host.reset()                    # a break; all four engines answer 6D 10 00
tx = asm.assemble(open("programs/uart_tx.s").read())
host.load(tx, 0)                # engine 0; its .cfg lines give 115200 baud
host.start(0)
host.send(b"Hello", 0)          # leaves on output 0, the board's jd[0]
host.link.wait(0.001)
print("%02X" % host.status(0))  # 1C: running, waiting for a byte, TX empty
```

## The driver's calls

A link is any object with `frames(words)`, which sends 24-bit frames and
returns one `(id, status, rx_head)` for each, `reset()` and `wait(seconds)`.
`SerialLink(port)` is the link for the bridge. `Host(link)` is the chip:

- `reset()`: resets; all four engines must answer `6D 10 00`.
- `xfer(cmd, eng, reg, data)`: one frame, returns `(id, status, rx_head)`.
  For a PEEK frame the last two are the read-back register, bits 15:8 and
  bits 7:0, and the driver takes no status from them. `status(eng)`: the
  status byte alone.
- `cfg(name, value, eng)`: writes one config register by its name, such as
  `"CLKDIV"`, or `"POLYH"` of the second bank. The chip clears POLYH at a
  write to POLY, so POLYH is written after it.
- `load(prog, eng, **cfg)`: PTR = 0, the words, then the program's `.cfg`
  values, which keywords override. `prog` is anything with `.words` and
  `.cfg`; a `.cfg2`, as the assembler makes it for `.cfg POLYH`, holds the
  values of the second bank. Those go last, with CFG2 frames, because a
  write to POLY clears POLYH. A running engine ignores PROG, so `load`
  raises: `stop` first.
- `start(eng)`: RUN with CLR, so the FIFOs are empty. `stop(eng)`: RUN = 0.
- `link_engines(dst, src)`: `src`'s RX FIFO feeds `dst`'s TX FIFO, with no
  host in between. `unlink(dst)` ends that.
- `push(byte, eng)`: one PUSH, returns whether it was accepted. `pop(eng)`:
  one POP, returns the byte or `None`.
- `send(data, eng)`: pushes all the bytes, in order. `receive(n, eng)`: pops
  until it has `n` bytes.

Every failure is a `HostError` whose message says what to check. `send` and
`receive` give up after 200 batches in a row that moved nothing, `receive`
also on RX_OVF, and the error's `moved` holds the bytes that did move.

Replies come back after a whole batch was sent, and a PUSH is accepted or
refused by the FIFO as it is when its own frame runs. So `send` never has
more pushes on their way than the free places it knows of in that TX FIFO,
and sends one alone when it knows of none: otherwise a refused byte could
end up behind a later one.

## The board steps

    python -m mockingbird.board --port NAME STEP

prints which switches and wires the step needs, waits for Enter (`--yes`
skips that), runs the step and prints whether the result is as expected, the
bytes that came back and one sentence. Exit code 0 is as expected, 1 not, 2
a port that cannot be opened. Each step begins with a reset and is a
function that returns `(ok, data, verdict)` and prints nothing.

| STEP | Function | Set | Expected back |
|---|---|---|---|
| `identify` | `identify` | all switches down | `6D 10 00`, four times |
| `wire` | `uart_wire` | a wire from jd[0] to jc[1] | the bytes sent |
| `echo` | `uart_echo_setup`, `uart_echo` | then sw[0] up | the bytes sent |
| `flash` | `flash_id` | sw[1] up | `20 BA 18` or `01 20 18` |
| `phy` | `phy_id` | sw[2] up | `2000 5C90` |

- `wire` runs `uart_tx.s` on engine 0 and `uart_rx.s` on engine 1 at 115200
  baud. `echo` links the two, so with sw[0] up the chip echoes a terminal at
  115200 baud with no host; `echo-setup` and `echo-check` are its halves.
- `flash` runs `spi_master.s` and sends command 9F, read ID, and nothing
  else. `--clkdiv N` slows its clock to 50 MHz / 6 / N.
- `phy` runs `mdio_controller.s` and reads registers 2 and 3 of the PHY at
  address 1. The expected values of `flash` and `phy` are the brief's.

The memory of the board build has steps of its own in
`mockingbird/board_memory.py`: `check`, `dead` and `flash`, with the same
`--port NAME`. `docs/arty-memory-brief.md` says what each needs. The memory
itself, and the button that kills it, are not in `fpga/` yet.

## Any program, two parts and four LEDs

Three more commands, each with the same `--port NAME`. All four switches are
down for them, except where the flash is meant. They need the memory of
`docs/arty-memory-brief.md`, which is not in `fpga/` yet: a build without it
has no program memory. The bitstream of December 28 comes from the chip with
64 words, and there only `load` works, with `mockingbird/load.py` copied into a
checkout of 9d317f2.

    python -m mockingbird.load --port NAME programs/uart_tx.s
    python -m mockingbird.load --port NAME programs/spi_master.s --push "3 0x9F 0 0 0"

`load` resets the chip, loads any program file with its `.cfg` lines onto
engine 0 (`--engine N`) and starts it. `--push` takes numbers and `--text`
letters. They go out in the order given, and the command ends; without them
it asks for lines of text until an empty one. Whatever the program pushes for
the host is printed in hex, after the start, after each line and at the end.
It pops while it pushes, so a program that answers every byte does not stop at
a full FIFO, and it gives up when the program takes no byte for 10 s. What the
bytes mean stands in the program's header.

    python -m mockingbird.parts --port NAME memory --text HELLO
    python -m mockingbird.parts --port NAME thermometer

- `memory` reads the first cells of a 24LC256, writes the text there and reads
  it back. What was there is lost. SDA is on ja[0] and SCL on ja[1], each with
  4.7 kohm to 3.3 V. It runs `i2c_pump.s`.
- `thermometer` measures with a DS18B20 until Ctrl-C, or `--count N` times.
  DQ is on ja[5] with 4.7 kohm to 3.3 V, and the sensor needs its supply on
  VDD. It runs `onewire.s` and checks the CRC of every reading.

    python -m mockingbird.leds --port NAME scene

`scene` blinks an LED on each of jd[0] to jd[3] with `pwm.s` on four engines,
waits while you press btn[0] and then Enter, stops all four, sets FALLBACK and
starts engine 0 from its own copy. It loads nothing the second time. Take the
wires off JA first: dead engines drive every pin at random. `blink` and
`rescue` are its halves. With the jumper JP2 on the board, opening the port can
reset the chip, and then `rescue` alone says so; `scene` keeps the port open.
The button is a part of the same memory.

## Not there yet

- Calls of `Host` that read the program memory back and set FALLBACK for
  engine 0 (`docs/isa-v1.md`, "Reading the program memory back" and "Engine 0
  without its macro"). `board_memory.py` and `leds.py` do both for their own
  steps.
- A link for a microcontroller on the host pins themselves. `Host` needs
  only the three link methods, but it has not run under MicroPython.
- A run on the real board.
