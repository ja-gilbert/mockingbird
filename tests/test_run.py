"""mockingbird/run.py, the command that runs one program on the model and shows
the pins: does it show what the model did, and do its inputs behave as its
help says? Written by Claude; see docs/ai-use.md."""
from pathlib import Path

import pytest

from mockingbird import asm, isa, model, run

REPO = Path(__file__).resolve().parents[1]
HZ = 50e6
BIT = 8 * 54        # clocks in a bit of programs/uart_tx.s and uart_rx.s at CLKDIV 54


def program(name):
    return asm.assemble((REPO / "programs" / f"{name}.s").read_text())


def uart_levels(data):
    """An 8N1 frame for each byte, as the level of every bit: start, bit 0 first, stop."""
    return [bit for byte in data for bit in [0] + [(byte >> k) & 1 for k in range(8)] + [1]]


def started(text, **how):
    return run.run(asm.assemble(text), limit=20000, **how)


def test_shows_the_frames_of_the_uart_sender():
    data = [0x55, 0xA3, 0x00, 0xFF]
    res, e = run.run(program("uart_tx"), push=data, limit=10 ** 6)
    points = run.levels(res, 0, "out")
    assert points[:2] == [(0, 0), (54, 1)]           # low from reset until the first SETP, one tick in
    first = points[2][0]
    line = [level for (t, level), (until, _) in zip(points[2:], points[3:] + [(res.end, 0)])
            for _ in range((until - t) // BIT)]
    assert all((until - t) % BIT == 0 for (t, _), (until, _) in zip(points[2:-1], points[3:]))
    assert line[:len(data) * 10] == uart_levels(data)
    assert [b for _, b in res.pushed] == data
    assert first > res.pushed[0][0] and first % 54 == 0   # after the port took the byte, on a tick
    assert "nothing more can happen" in res.why and e.stalled


def test_is_the_model_and_nothing_else():
    """The same program in the bare model, with the same host: the same pin on every clock."""
    data = [0x12, 0xFE, 0x80]
    res, _ = run.run(program("uart_tx"), push=data, time=30000)
    chip = model.Chip()
    chip.clock(run.SETTLE)
    chip.trace.clear()
    chip.load(program("uart_tx"))
    chip.start()
    host = model.Host(chip)
    host.send(*data)
    for _ in range(30000):
        host.clock()
        chip.clock()
    points = run.levels(res, 0, "out")
    shown = [level for (t, level), (until, _) in zip(points, points[1:] + [(res.end, 0)]) for _ in range(until - t)]
    assert shown == [0] + chip.pin_trace(0)[:-1]     # a level is shown from the edge that made it
    assert res.end == 30000 and res.why == "the time given with --time is over"


def square(pin, t):
    """What the comparison below puts on inputs 0 to 4: each a square wave of its own period."""
    return (t // (700 + 400 * pin)) & 1


def bare(prog, data, n, cfg, pullup):
    """The model with nothing of run.py around it, for n clocks: a host that pushes
    data and pops, square waves on inputs 0 to 4, the pads reading their own level
    while they drive and their pull-up otherwise. -> [(out, oe, input levels)], one
    entry for every clock, as they stand before that clock's edge."""
    chip = model.Chip()
    pins = chip.pins

    def wire(t):
        level = 0
        for pin in range(isa.NPINS):
            if pin >= 8 and (pins.oe >> (pin - 8)) & 1:
                bit = (pins.out >> pin) & 1
            elif pin < 5:
                bit = square(pin, t)
            else:
                bit = int(pin in pullup)
            level |= bit << pin
        return level

    pins.inp = wire(0)
    chip.clock(4)               # the levels of time 0 go through the synchronizer before the start
    chip.load(prog, **cfg)
    chip.start()
    host = model.Host(chip, pop=True)
    host.send(*data)
    seen = []
    for t in range(n):
        pins.inp = wire(t)
        seen.append((pins.out, pins.oe, pins.inp))
        host.clock()            # the order the model asks for: the host first
        chip.clock()
    return seen, host.rx


def spread(points, n):
    """[(clock, level)] -> the level in every clock up to n."""
    return [level for (t, level), (until, _) in zip(points, points[1:] + [(n, 0)]) for _ in range(until - t)]


@pytest.mark.parametrize("cfg, pullup, n", [
    ({}, set(range(8, 16)), 12000),         # each program at its own speed, a pull-up on every pad
    ({"CLKDIV": 1}, set(), 6000),           # an instruction every clock, nothing on the pads
], ids=["own speed", "CLKDIV 1"])
def test_every_program_is_shown_as_the_bare_model_runs_it(cfg, pullup, n):
    """For every program of the repository: all sixteen outputs, the eight directions and
    the level on every input, on every clock, and the bytes the host pops, are those of
    the model run without run.py. Then the lists that the command prints from them."""
    data = [0x55, 0xA3, 0x00, 0xFF, 0x0F]
    drive = {pin: [(t, square(pin, t)) for t in range(0, n, 700 + 400 * pin)] for pin in range(5)}
    for file in sorted((REPO / "programs").glob("*.s")):
        prog = asm.assemble(file.read_text())
        seen, popped = bare(prog, data, n, cfg, pullup)
        res, _ = run.run(prog, push=data, pop=True, time=n, drive=drive, pullup=pullup, cfg=cfg)
        times = [t for t, *_ in res.changes]
        assert times == sorted(set(times)) and res.end == n, file.name
        state = spread([(t, (out, oe, wire & 0xFFFF)) for t, out, oe, wire in res.changes], n)
        assert state == seen, file.name
        assert [b for _, b in res.popped] == popped, file.name
        for pin in range(isa.NPINS):
            if pin < 8:
                assert spread(run.levels(res, pin, "out"), n) == [(out >> pin) & 1 for out, _, _ in seen], file.name
            if pin < 5:
                assert spread(run.levels(res, pin, "in"), n) == [square(pin, t) for t in range(n)], file.name
            if pin >= 8:
                pad = [(inp >> pin) & 1 if (oe >> (pin - 8)) & 1 or pin in pullup else "z" for _, oe, inp in seen]
                assert spread(run.levels(res, pin, "pad"), n) == pad, file.name


def test_a_driven_input_reaches_the_program():
    data = [0x55, 0x0F, 0xC1]
    steps, t = [(0, 1)], 1000
    for level in uart_levels(data):
        steps.append((t, level))
        t += BIT
    res, _ = run.run(program("uart_rx"), pop=True, drive={1: steps}, limit=10 ** 6)
    assert [b for _, b in res.popped] == data
    points = run.levels(res, 1, "in")
    assert points[0] == (0, 1) and points[1] == (1000, 0)   # at the clock that was asked for


def test_the_synchronizer_delay_of_a_driven_input():
    """docs/isa-v0.md: a level present before clock edge t is seen by an instruction executing at
    edge t + 2 or later. A level given for clock 100 is on the wire from edge 100 on, so before
    edge 101: the WAIT completes at edge 103 and the SETP after it at 104."""
    text = ".pin A 1\n.pin B 0\nWAIT PIN A, 1\nSETP PIN B, 1\nstop: WAIT PIN A, 0\n"
    res, _ = started(text, drive={1: [(0, 0), (100, 1)]}, trace=2)
    assert [t for t, *_ in res.executed] == [103, 104]
    assert run.levels(res, 0, "out") == [(0, 0), (104, 1)]


PAD = """.pin P 8
.cfg SHIFT 0
      SETP PIN P, 0
      SETP DIR P, 0 [3]
      IN   PIN P, 1         ; nobody drives the pad
      PUSH
      SETP DIR P, 1 [3]
      IN   PIN P, 1         ; the program pulls it low
      PUSH
      SETP DIR P, 0
stop: PULL
"""


def test_a_pad_reads_its_own_level_a_pull_up_or_nothing():
    res, _ = started(PAD, pop=True, pullup={8})
    assert [b for _, b in res.popped] == [1, 0]
    assert [level for _, level in run.levels(res, 8, "pad")] == [1, 0, 1]
    res, _ = started(PAD, pop=True)
    assert [b for _, b in res.popped] == [0, 0]
    assert [level for _, level in run.levels(res, 8, "pad")] == ["z", 0, "z"]
    res, _ = started(PAD, pop=True, drive={8: [(0, 1)]})
    assert [b for _, b in res.popped] == [1, 0] and not res.fights     # a 1 from outside is no fight


def test_a_pad_driven_high_against_a_zero_is_reported():
    text = ".pin P 8\nSETP PIN P, 1\nSETP DIR P, 1\nstop: PULL\n"
    res, _ = started(text, drive={8: [(0, 0)]})
    assert res.fights == {8: 2}
    assert run.levels(res, 8, "pad") == [(0, 0), (2, 1)]


def test_loop_wires_an_output_to_an_input():
    text = ".pin A 0\n.pin B 1\nSETP PIN A, 1 [3]\nIN PIN B, 1\nPUSH\nstop: PULL\n"
    res, _ = started(text, pop=True, loop={1: 0})
    assert [b for _, b in res.popped] == [1]
    res, _ = started(text, pop=True)
    assert [b for _, b in res.popped] == [0]


LOOPED = """.pin P 8
.pin B 1
.cfg SHIFT 0
      SETP PIN P, 0
      SETP DIR P, 0 [3]
      IN   PIN B, 1         ; the pad is let go, and its latch holds 0
      PUSH
      SETP DIR P, 1 [3]
      IN   PIN B, 1         ; the pad drives 0
      PUSH
      SETP DIR P, 0
      SETP PIN P, 1 [3]
      IN   PIN B, 1         ; let go again, and the latch holds 1
      PUSH
stop: PULL
"""


def test_loop_from_a_pad_is_the_level_on_its_wire():
    """A wire from pad 8 to input 1 carries what is on the pad's wire, which is the
    pad's latch only while the pad drives."""
    res, _ = started(LOOPED, pop=True, loop={1: 8}, pullup={8})
    assert [b for _, b in res.popped] == [1, 0, 1]
    assert [level for _, level in run.levels(res, 1, "in")] == [1, 0, 1]
    assert [level for _, level in run.levels(res, 8, "pad")] == [1, 0, 1]
    res, _ = started(LOOPED, pop=True, loop={1: 8})
    assert [b for _, b in res.popped] == [0, 0, 0]
    assert [level for _, level in run.levels(res, 1, "in")] == ["z", 0, "z"]
    res, _ = started(LOOPED, pop=True, loop={1: 8}, drive={8: [(0, 1)]})
    assert [b for _, b in res.popped] == [1, 0, 1]
    res, _ = started(LOOPED, pop=True, loop={1: 8}, drive={8: [(0, 0)]})
    assert [b for _, b in res.popped] == [0, 0, 0]
    assert [level for _, level in run.levels(res, 1, "in")] == [0]


def test_loop_into_a_pad():
    """Output 0 wired to pad 9: the pad reads the output while it does not drive."""
    text = (".pin A 0\n.pin P 9\n.cfg SHIFT 0\nSETP PIN A, 1 [3]\nIN PIN P, 1\nPUSH\n"
            "SETP PIN A, 0 [3]\nIN PIN P, 1\nPUSH\nstop: PULL\n")
    res, _ = started(text, pop=True, loop={9: 0})
    assert [b for _, b in res.popped] == [1, 0]
    assert [level for _, level in run.levels(res, 9, "pad")] == [0, 1, 0]


@pytest.mark.parametrize("how, said", [
    (dict(loop={5: 0}), "inputs 5, 6 and 7 are the host port's"),
    (dict(loop={7: 8}), "inputs 5, 6 and 7 are the host port's"),
    (dict(loop={1: 0}, drive={1: [(0, 1)]}), "--drive gives input 1 its level already"),
    (dict(loop={8: 8}), "a pad reads its own level without a wire"),
    (dict(loop={1: 8, 8: 0}), "pad 8 gets its own level from --loop 8=0"),
])
def test_wires_that_are_refused(how, said):
    with pytest.raises(run.RunError) as stop:
        started(LOOPED, **how)
    assert said in str(stop.value)


def test_a_level_that_is_there_from_the_start_is_seen_by_the_first_instruction():
    """The run begins with the levels of time 0 already through the synchronizer."""
    text = ".pin B 1\n.pin P 8\n.cfg SHIFT 0\nIN PIN B, 1\nPUSH\nIN PIN P, 1\nPUSH\nstop: PULL\n"
    res, _ = started(text, pop=True, drive={1: [(0, 1)]}, pullup={8}, trace=1)
    assert [b for _, b in res.popped] == [1, 1]
    assert res.executed[0][0] == 1                      # the first instruction completes at edge 1
    res, _ = started(text, pop=True)
    assert [b for _, b in res.popped] == [0, 0]


def test_an_input_that_changes_as_the_chip_moves_a_pin_gives_one_entry():
    """Pad 8 is let go at edge 2, and at that clock the level from outside changes: no
    level of no length in the list."""
    text = ".pin P 8\nSETP DIR P, 1\nSETP DIR P, 0\nstop: PULL\n"
    res, _ = started(text, drive={8: [(0, 0), (2, 1)]})
    assert run.levels(res, 8, "pad") == [(0, 0), (2, 1)]
    assert [t for t, *_ in res.changes] == sorted({t for t, *_ in res.changes})


def test_times():
    assert run.clocks("100us", HZ) == 5000
    assert run.clocks("2.5ms", HZ) == 125000
    assert run.clocks("40ns", HZ) == 2
    assert run.clocks("1s", HZ) == 50_000_000
    assert run.clocks("8.68us", HZ) == 434
    assert run.clocks("12t", HZ, 54) == 648
    assert run.clocks("700", HZ) == 700
    for bad in ("", "us", "-3us", "1.5", "3 ms x", "0x10", "1e3us"):
        with pytest.raises(run.RunError):
            run.clocks(bad, HZ)
    assert run.span(432, HZ) == "8.64 us" and run.span(1, HZ) == "20 ns"
    assert run.span(125000, HZ) == "2.5 ms" and run.span(50_000_001, HZ) == "1 s"


def test_waves(tmp_path):
    assert run.wave("1:100us,0:8.68us,1", HZ, 1) == [(0, 1), (5000, 0), (5434, 1)]
    assert run.wave("z:10 0:2t 1", HZ, 54) == [(0, None), (10, 0), (118, 1)]
    file = tmp_path / "wave.txt"
    file.write_text("# a start bit\n1:100us   # idle\n0:8.68us\n1\n")
    assert run.wave(f"@{file}", HZ, 1) == [(0, 1), (5000, 0), (5434, 1)]
    for bad in ("", "2:10us", "1:0", "1:10us,0:xx", "high:3us"):
        with pytest.raises(run.RunError):
            run.wave(bad, HZ, 1)


def test_a_program_that_never_waits_ends_at_the_limit():
    res, e = run.run(asm.assemble(".pin A 0\nloop: SETP PIN A, 1\nSETP PIN A, 0\nJMP loop\n"), limit=3000)
    assert res.end == 3000 and "still at work after 3000 clocks" in res.why and not e.stalled
    assert len(run.levels(res, 0, "out")) == 2001        # the level at time 0, then two edges every 3 clocks


def test_the_run_does_not_end_before_the_engine_has_seen_the_last_byte_or_edge():
    """A slow tick: the engine still shows 'waiting' for up to CLKDIV clocks after what it waits for came."""
    text = ".pin A 0\n.cfg CLKDIV 5000\nloop: PULL\nSETP PIN A, 1\nSETP PIN A, 0\nJMP loop\n"
    res, _ = run.run(asm.assemble(text), push=[1, 2, 3], limit=10 ** 6)
    assert len(run.levels(res, 0, "out")) == 7 and "nothing more can happen" in res.why
    text = ".pin A 0\n.pin B 1\n.cfg CLKDIV 5000\nloop: WAIT PIN B, 1\nSETP PIN A, 1\nWAIT PIN B, 0\nSETP PIN A, 0\nJMP loop\n"
    res, _ = run.run(asm.assemble(text), drive={1: [(0, 0), (30000, 1), (60000, 0)]}, limit=10 ** 6)
    assert [t for t, _ in run.levels(res, 0, "out")] == [0, 40000, 70000] and "nothing more can happen" in res.why


def test_a_word_that_was_not_loaded_is_reported():
    res, _ = started(".pin A 0\nSETP PIN A, 1\n")
    assert len(res.notes) == 1 and "executed word 1, which this program did not load" in res.notes[0]
    res, _ = started(".pin A 0\nSETP PIN A, 1\nstop: PULL\n")
    assert res.notes == []


@pytest.mark.parametrize("limit, shown", [(100, 103), (0, 3)])
def test_a_wait_with_a_limit_runs_out_before_the_run_ends(limit, shown):
    """docs/isa-v1.md, "WAIT with a limit": it stalls for X ticks and then goes on by itself, so
    the run has not come to rest while it counts. SET, X stalls, the last look and the SETP."""
    text = f".pin A 0\n.pin B 1\n.cfg CLKDIV 10\nSET X, {limit}\nWAIT PIN B, 1, LIMIT\nSETP PIN A, 1\nstop: PULL\n"
    res, e = started(text)
    assert run.levels(res, 0, "out") == [(0, 0), (shown * 10, 1)]
    assert "nothing more can happen" in res.why and e.x == 0
    if limit:
        res, e = started(text, time=500)            # 50 ticks: the SET and 49 stalls
        assert run.counting(e) and "and its limit is 51 more ticks" in run.where(e, asm.assemble(text))
    plain = text.replace(", LIMIT", "")
    res, e = started(plain)
    assert res.end < 200 and e.stalled and not run.counting(e)      # without a limit it waits for good
    assert "limit" not in run.where(e, asm.assemble(plain))
    res, e = started(".word 0x50c0\n")              # a PULL with its ignored bit 6 set waits for good too
    assert res.end < 200 and e.stalled


LASTED = ".pin A 0\n.cfg START 1\n.cfg LAST 2\nNOP\nSETP PIN A, 1\nSETP PIN A, 0\nstop: PULL\n"


def test_the_last_word_is_shown_and_set_by_its_name(capsys, tmp_path):
    """START and LAST share a register. The command shows them as the assembler file names
    them, and --cfg sets one without the other."""
    file = tmp_path / "last.s"
    file.write_text(LASTED)
    run.main([str(file), "--time", "9"])
    out = capsys.readouterr().out
    assert "config: START = 1, LAST = 2." in out
    res = run.main([str(file), "--time", "9"])
    assert run.levels(res, 0, "out") == [(0, 0), (1, 1), (2, 0), (4, 1), (5, 0), (7, 1), (8, 0)]
    res = run.main([str(file), "--time", "9", "--cfg", "START=0"])
    assert run.levels(res, 0, "out") == [(0, 0), (2, 1), (3, 0), (5, 1), (6, 0), (8, 1), (9, 0)]
    capsys.readouterr()
    res = run.main([str(file), "--time", "9", "--cfg", "last=3"])
    assert run.levels(res, 0, "out") == [(0, 0), (1, 1), (2, 0)]       # on to the PULL, which stays
    assert "config: START = 1, LAST = 3." in capsys.readouterr().out


def test_the_upper_half_of_the_polynomial(capsys, tmp_path):
    """CRC ONES fills up to the top bit of POLYH and POLY, so SWAP brings ones down only with POLYH."""
    file = tmp_path / "crc.s"
    file.write_text(".cfg POLY 0x8320\n.cfg POLYH 0xEDB8\nCRC ONES\nCRC SWAP\nMOV X, CRCL\nstop: PULL\n")
    run.main([str(file)])
    out = capsys.readouterr().out
    assert "config: POLY = 33568, POLYH = 60856." in out and "X = 255, " in out
    run.main([str(file), "--cfg", "POLYH=0"])
    assert "X = 0, " in capsys.readouterr().out


def test_cfg_takes_what_a_cfg_line_takes():
    for name, top in run.CFG_TOP.items():
        asm.assemble(f".cfg {name} {top}\nNOP\n")
        with pytest.raises(asm.AsmError):
            asm.assemble(f".cfg {name} {top + 1}\nNOP\n")


def test_trace_lists_what_was_executed():
    res, _ = started(".pin A 0\nSET X, 5\nMOV Y, ~X\nSETP PIN A, 1\nstop: PULL\n", trace=10)
    assert [(t, pc, x, y) for t, pc, _, x, y, _, _ in res.executed] == [(1, 0, 5, 0), (2, 1, 5, 250), (3, 2, 5, 250)]
    res, _ = started(".pin A 0\nloop: SETP PIN A, 1\nJMP loop\n", trace=7)
    assert len(res.executed) == 7


def test_chart_and_runs():
    text = ".pin A 0\n.pin P 9\nSETP PIN A, 1 [2]\nSETP PIN A, 0 [3]\nSETP DIR P, 1\nSETP PIN A, 1\nstop: PULL\n"
    prog = asm.assemble(text)
    res, _ = run.run(prog, time=12, limit=100)
    rows = run.signals(res, prog, {}, {}, set())
    assert rows == [("out 0 A", 0, "out"), ("pad 9 P", 9, "pad")]
    lines = run.chart(rows, res, HZ, 0, 12, 12)
    assert lines[0] == "out 0 A  _/--\\____/--"            # an edge is shown where the new level begins
    assert lines[1] == "pad 9 P  ........____"
    assert "one column is 1 clock = 20 ns" in lines[-1]
    assert run.chart(rows, res, HZ, 0, 12, 3)[0] == lines[0]      # never narrower than 20 columns
    wide = run.chart(rows, res, HZ, 0, 12, 20)
    res2, _ = run.run(prog, time=48, limit=100)
    assert run.chart(rows, res2, HZ, 0, 48, 24)[0] == "out 0 A  /-\\_/" + 19 * "-"      # two clocks a column
    assert wide[0] == lines[0]
    assert run.runs_text(run.levels(res, 0, "out"), 12, HZ, 1, 60) == [
        "0 for 20 ns", "1 for 60 ns", "0 for 100 ns", "1 for 60 ns (to the end)"]
    assert run.runs_text(run.levels(res, 0, "out"), 12, HZ, 1, 2)[2].startswith("... and 2 more")
    assert run.signals(res, prog, {}, {}, set(), only={9}) == [("pad 9 P", 9, "pad")]


def test_vcd(tmp_path):
    text = ".pin A 0\n.pin P 9\nSETP PIN A, 1 [2]\nSETP PIN A, 0 [3]\nSETP DIR P, 1\nstop: PULL\n"
    prog = asm.assemble(text)
    res, _ = run.run(prog, time=12, limit=100)
    file = tmp_path / "pins.vcd"
    run.write_vcd(file, run.signals(res, prog, {}, {}, set()), res, HZ)
    assert file.read_text().split("\n") == [
        "$timescale 1ps $end", "$scope module mockingbird $end",
        "$var wire 1 ! out_0_A $end", '$var wire 1 " pad_9_P $end',
        "$upscope $end", "$enddefinitions $end",
        "#0", "0!", 'z"', "#20000", "1!", "#80000", "0!", "#160000", '0"', "#240000", ""]


def test_the_command(capsys, tmp_path):
    vcd = tmp_path / "tx.vcd"
    run.main([str(REPO / "programs" / "uart_tx.s"), "--push", "0x55", "--width", "90", "--vcd", str(vcd)])
    out = capsys.readouterr().out
    assert f"8 of {isa.DEPTH} words" in out and "A tick is 54 clocks = 1.08 us at 50 MHz." in out
    assert out.count("  0 for 8.64 us = 8 ticks\n") == 5 and out.count("  1 for 8.64 us = 8 ticks\n") == 4
    assert "host: the port took 0x55 at" in out
    assert "engine: waiting (the TX FIFO is empty: it waits for a byte from the host) at word 1: loop:  PULL" in out
    assert vcd.read_text().count("\n0!") == 6
    assert all(len(line) <= 90 for line in out.split("\n") if line.startswith("out 0 TX "))
    wave = "1:20us," + ",".join(f"{b}:{BIT}" for b in uart_levels([0x41])) + ",1"
    run.main([str(REPO / "programs" / "uart_rx.s"), "--pop", "--drive", f"RX={wave}", "--cfg", "CLKDIV=54"])
    assert "host: popped 0x41 at" in capsys.readouterr().out


@pytest.mark.parametrize("args, said", [
    (["--drive", "5=1"], "inputs 5, 6 and 7 are the host port's"),
    (["--loop", "6=0"], "inputs 5, 6 and 7 are the host port's"),
    (["--drive", "1=3:10us"], "bad level"),
    (["--pullup", "3"], "only the pads, 8 to 15"),
    (["--push", "256"], "256 is not a byte"),
    (["--push", "0b11"], "bad number"),
    (["--time", "soon"], "bad time"),
    (["--cfg", "CTRL=1"], "the registers are CLKDIV"),
    (["--cfg", "START=256"], "START is 0 to 255"),
    (["--cfg", "LAST=0"], "LAST is 1 to 255"),
    (["--show", "16"], "pin 16 does not exist"),
])
def test_what_the_command_refuses(args, said):
    with pytest.raises(SystemExit) as stop:
        run.main([str(REPO / "programs" / "uart_tx.s")] + args)
    assert said in str(stop.value)


def test_an_assembler_error_is_shown_with_its_line(tmp_path):
    file = tmp_path / "bad.s"
    file.write_text(".pin A 0\nSETP PIN A, 2\n")
    with pytest.raises(SystemExit) as stop:
        run.main([str(file)])
    assert "line 2: value must be 0 or 1" in str(stop.value)
    with pytest.raises(SystemExit) as stop:
        run.main([str(tmp_path / "none.s")])
    assert "none.s" in str(stop.value)


def test_every_program_of_the_repository_runs():
    """No program makes the command fall over, whatever it does with nothing connected."""
    for file in sorted((REPO / "programs").glob("*.s")):
        prog = asm.assemble(file.read_text())
        res, e = run.run(prog, push=[1, 2, 3], pop=True, limit=4000, pullup={8, 9})
        rows = run.signals(res, prog, {}, {}, {8, 9})
        assert run.chart(rows, res, HZ, 0, res.end, 60) and run.where(e, prog), file.name
        assert 0 < res.end <= 4000 and len(prog.words) <= isa.DEPTH
