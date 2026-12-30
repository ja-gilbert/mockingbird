Written by Claude, as the second writer of this program; see ../README.md.
From the next line on the file is as that writer delivered it.

# Notes: PS/2 host to device, second writer

Stopped because the program passes its tests (well inside 45 minutes).
second.s: 64 words, both pages. CLKDIV 25, tick 0.5 us.

## Unclear or silent, and what I chose
- Stop bit: the definition reports "8 data bits and 1 stop bit"; I send parity too, as its frame and step 8 say.
- Parity: odd over the 8 data bits and the parity bit.
- Pulse count: falls 1-9 take data and parity, fall 10 lets Data go (stop), fall 11 is the acknowledge (steps 4-11; pulse 11 is named).
- Step 10 (Data low) before step 11 (Clock low): I do not wait for Data; I read it at least 4 us after fall 11. A device that is late with Data but has it low by then counts as acknowledging.
- Clock low "at least 100 us" and Data low: I read it as Data low after the 100 us, as the steps order it. Clock stays low 6 us more.
- 15 ms starts at our Clock low (as written). The device is given 15.14 ms, so none inside the limit is refused.
- 2 ms: start not stated. I count from the device's first Clock fall. Given up between 1.93 and 1.98 ms, never after 2 ms. A frame of 11 pulses with legal clocks takes at most 1.1 ms.
- "The host reports an error": the sheet has only 0x00 and 0x01, so every timeout pushes 0x01.
- After a timeout: the definition says only that the host can abort. I abort (Clock low 105 us, Data let go, Clock let go) so that a slow device does not take the rest as bits.
- No device: 0x01 after 15.25 ms, wires free. Device that stops clocking: 0x01 about 2.1 ms after its first fall. Then the next byte is served.
- When the result is pushed: not stated. At fall 11, before the device has let go (step 12). An acknowledged byte stays 0x00 if the release is late.
- Step 12 has no limit given: the program waits about 2 ms for both wires high, then goes on anyway. The same wait runs after a CLR.
- Device in the middle of sending: the host may inhibit at any time, so a push can cut off a device's frame. The program does not look out for one beyond that wait for both wires high.
- Clock glitches: definition silent, no filter apart from the spacing of the polls.

## Measured (try_frames.py, try_errors.py; pads without delay)
| What | Measured | Limit |
|---|---|---|
| Clock held low by the host | 111 us | at least 100 |
| Clock low to Data low | 105 us | after 100 |
| Data low to Clock let go | 6 us | Data first |
| Clock fall to Data change | 1.6 to 12.0 us | inside the low phase, 30 us at least |
| Data change to Clock rise | 19.2 us at least | while Clock is low |
| Fall 11 to result | 7.1 to 14.3 us | none given |
| Give up without a clock | 15.14 ms after Clock low | 15 ms |
| First fall accepted at | 14.99 ms after Clock low | up to 15 ms |
| Give up inside a frame | 1.929 to 1.982 ms after fall 1 | 2 ms |
| Device clock, equal phases | 11 to 98 us each, 45.5 to 5.1 kHz | 30 to 50 us, 10 to 16.7 kHz |
| Shortest low (high 40 us) | 11 us | 30 us |
| Shortest high (low 40 us) | 8 us | 30 us |

The device-clock rows come from ten bytes at each setting, each at another phase
to the poll. The low phase must exceed the worst fall-to-Data time (12.0 us), so
12.5 us is the figure to rely on, not 11. Also passed: all 256 bytes back to back
at 30/30 us; wires that take 5 us to rise; acknowledge set 5 or 25 us before
fall 11 and let go 5 us before to 5 us after the last rise; no acknowledge; clock
stopping after each of falls 1 to 10; Clock or Data stuck low; CLR in mid-frame;
host not popping. try_bench.py spoils the program in five ways; all are caught.

## What the program does not do
- Receive from the device, resend a byte, or read the 0xFA reply.
- Tell the host why it failed (no clock, frame too long, no acknowledge).
- Finish a frame cut by a CLR: the wires are let go and the device is left in mid-frame until the next byte.
- Start in step with a device that pulls Clock low within about 1 us of our release: not tested.

## Files opened, commands run
Files: TASK.md, definition.md, sheet.md, isa-v0.md, isa-v1.md, mockingbird/asm.py,
isa.py, model.py, and my own second.s, try_common.py, try_frames.py, try_errors.py,
try_bench.py, NOTES.md. Nothing outside this folder.
Commands: cd, ls, cat, sed, rm (my own two logs), time, timeout, and
/tmp/venv/bin/python on my tests and on short inline scripts. No network, no git.
