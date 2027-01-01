# Write one small program for my chip, from its documents

![Eight instructions of a UART transmitter and the pin they drive](example.svg)

Mockingbird is a small chip that runs programs like this one. A new protocol
is meant to be a new program and not new hardware. It is my entry in Jane
Street's
[protocol emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/).

All 62 programs so far are by me or by Claude, the AI model I work with, and
Claude also wrote most of the documents. So nobody knows whether somebody who
has never seen the chip can write one. **Would you try, and tell me where the
documents lose you?** I'd guess an evening. You need git and Python 3.8 or
later, no hardware and no Verilog.

## Try it

```
git clone https://github.com/ja-gilbert/mockingbird
cd mockingbird
git checkout guest-1
python -m mockingbird.run programs/uart_tx.s --push 0x55
```

This runs the program of the picture (on some systems the command is `python3`
or `py`) and draws the pin. The line starts like this, coarser in a narrow
window:

```
out 0 TX  _/---\_______/-------\_______/-------\_______/--------\_____ ...
```

`guest-1` is a frozen copy of the chip and its documents. Your copy of this
page is an older and longer one that asks for the same.

## Pick one

| | Protocol | What it is |
|---|---|---|
| 1 | IrDA SIR | bytes as pulses of infrared light |
| 2 | Apple Desktop Bus | keyboards and mice of old Macs |
| 3 | HDQ | battery gauges |
| 4 | SDI-12 | weather and soil sensors |
| 5 | DCC | model trains |

[The list](https://github.com/ja-gilbert/mockingbird/blob/guest-1/docs/guest-program/protocols.md)
links each definition and says what "works" means, in numbers that the command
prints. I think 1 is the easiest and 5 the hardest.

## Read

| | In your copy | Which part |
|---|---|---|
| 1 | `docs/info.md` | "How it works" |
| 2 | `docs/isa-v0.md` | all but "Host port": the command plays the host |
| 3 | `docs/isa-v1.md`, what changed since | "Parameters", "Program memory in two pages", "Assembler checks", "The last word", "Far jump", and in "Sentences made exact" the part "In version 0" |
| 4 | `programs/` | `uart_tx.s`, `uart_rx.s`, `ws2812.s`, `onewire.s` |

If you want more: "WAIT with a limit", "CRC register" and "CRC of 32 bits" in
`docs/isa-v1.md`.

## Write and run

Put your program anywhere, for example `my/irda_tx.s`, and run it:

```
python -m mockingbird.run my/irda_tx.s --push 0x55,0x0f
```

| Option | What it does |
|---|---|
| `--push 0x55,7` | bytes that the host hands to your program, which takes them with PULL |
| `--pop` | print the bytes that your program hands back with PUSH |
| `--pullup 8` | a pull-up on pad 8 |
| `--time 3ms` | how long to run |
| `--all` | every level of a pin, not only the first 60 |
| `--trace` | every instruction as it executes |
| `--vcd pins.vcd` | a file for a waveform viewer |

`--help` has the rest.

## Tell me

- **You were lost and stopped:** say where. One sentence helps.
- **You have a program, finished or not:** send the `.s` file, the command
  lines you ran with their output, and
  [the short form](https://github.com/ja-gilbert/mockingbird/blob/guest-1/docs/guest-program/feedback.md).
  Please use a direct message where you found this, by January 10, 2027. A link
  to a gist is fine. An issue here works too, but everybody can read it.

Use an AI assistant if you like, and say so. Note what you opened beside the
list above. Please send yours before you look at another guest's. Questions are
welcome where you found this.

I publish what comes back, questions included, good or bad, with your name or
without, and programs under the repository's license (Apache 2.0). By sending a
program you agree to that. You can take yours back until January 18. [How a
result is recorded](record.md) has the details.

Thank you! Jamie

*Claude wrote this page, the picture, the list, the form and
mockingbird/run.py; see docs/ai-use.md. The request is mine.*
