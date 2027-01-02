"""The comparison of two chips' wiring in verification/gds/read_gds.py, on a small chip.

Written by Claude (docs/ai-use.md). The truth comes from trying every way to pair the inner nets, which a small chip
allows. The check on a real GDS needs docker and runs in .github/workflows/read_gds.yaml.
"""
import collections
import importlib.util
import itertools
import random
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "verification" / "gds" / "read_gds.py"
spec = importlib.util.spec_from_file_location("read_gds", FILE)
read_gds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(read_gds)

PINS = ["clk", "a", "b", "y", "z"]
CHIP = {                                    # two macros that hang on the same address, and gates around them
    "m0": ("RAM", {"CLK": "clk", "A<0>": "n0", "A<1>": "n1", "Q<0>": "n2", "Q<1>": "n3"}),
    "m1": ("RAM", {"CLK": "clk", "A<0>": "n0", "A<1>": "n1", "Q<0>": "n4", "Q<1>": "n5"}),
    "g0": ("buf", {"A": "a", "X": "n0"}),
    "g1": ("buf", {"A": "b", "X": "n1"}),
    "g2": ("nand", {"A": "n2", "B": "n4", "Y": "y"}),
    "g3": ("nand", {"A": "n3", "B": "n5", "Y": "z"}),
}


def copied(chip, rnd):
    """The chip with other names for its cells and inner nets, in another order."""
    nets = sorted({n for _, pins in chip.values() for n in pins.values()} - set(PINS))
    new = dict(zip(nets, rnd.sample([f"${k}" for k in range(len(nets))], len(nets)))) | {p: p for p in PINS}
    cells = [(kind, {p: new[n] for p, n in pins.items()}) for kind, pins in chip.values()]
    rnd.shuffle(cells)
    return {f"${k}": cell for k, cell in enumerate(cells)}


def truly_the_same(one, other):
    def listed(chip, names):
        return collections.Counter((kind, *sorted((p, names.get(n, n)) for p, n in pins.items())) for kind, pins in chip.values())
    inner = [sorted({n for _, pins in chip.values() for n in pins.values()} - set(PINS)) for chip in (one, other)]
    want = listed(other, {})
    return len(inner[0]) == len(inner[1]) and any(
        listed(one, dict(zip(inner[0], order))) == want for order in itertools.permutations(inner[1]))


def test_a_copy_with_other_names_is_the_same():
    for seed in range(20):
        copy = copied(CHIP, random.Random(seed))
        differ, nets, cells = read_gds.same_wiring(copy, CHIP, PINS)
        assert not differ
        assert sorted(cells.values()) == sorted(CHIP)
        assert all(CHIP[cells[name]][0] == kind for name, (kind, _) in copy.items())
        assert len(set(nets.values())) == len(nets)


def test_every_wire_on_another_net_gets_the_right_answer():
    """Every pin of every cell on every other net, and every two pins exchanged."""
    places = [(cell, pin) for cell, (_, pins) in CHIP.items() for pin in pins]
    nets = sorted({n for _, pins in CHIP.values() for n in pins.values()})
    edits = [{place: net} for place in places for net in nets]
    edits += [{(c, p): CHIP[d][1][q], (d, q): CHIP[c][1][p]} for (c, p), (d, q) in itertools.combinations(places, 2)]
    answers = collections.Counter()
    for k, edit in enumerate(edits):
        wrong = {c: (kind, {p: edit.get((c, p), n) for p, n in pins.items()}) for c, (kind, pins) in CHIP.items()}
        same = truly_the_same(wrong, CHIP)
        answers[same] += 1
        assert (not read_gds.same_wiring(copied(wrong, random.Random(k)), CHIP, PINS)[0]) == same, edit
    assert answers[True] > 20 and answers[False] > 300


def test_swapped_pins_of_the_chip_and_lost_cells_are_noticed():
    swap = {"a": "b", "b": "a"}
    crossed = {c: (kind, {p: swap.get(n, n) for p, n in pins.items()}) for c, (kind, pins) in CHIP.items()}
    assert read_gds.same_wiring(crossed, CHIP, PINS)[0]
    for name in CHIP:
        fewer = {c: cell for c, cell in CHIP.items() if c != name}
        assert read_gds.same_wiring(fewer, CHIP, PINS)[0] and read_gds.same_wiring(CHIP, fewer, PINS)[0]


def test_gates_that_look_alike():
    """Two that hang on one net and drive nothing: no order is the right one, and any will do."""
    twins = CHIP | {"t0": ("buf", {"A": "n0", "X": "u0"}), "t1": ("buf", {"A": "n0", "X": "u1"})}
    assert not read_gds.same_wiring(copied(twins, random.Random(1)), twins, PINS)[0]
    other = twins | {"t1": ("buf", {"A": "n1", "X": "u1"})}
    assert read_gds.same_wiring(copied(other, random.Random(1)), twins, PINS)[0]


def test_a_pin_that_is_open_everywhere():
    """IHP's rules leave such a pin out, here the output of a buffer. A lost connection is still noticed."""
    chip = CHIP | {"load": ("big_buf", {"A": "n0", "X": "u0"})}
    found = CHIP | {"load": ("big_buf", {"A": "n0"})}
    assert not read_gds.same_wiring(copied(found, random.Random(1)), chip, PINS)[0]
    lost = CHIP | {"load": ("big_buf", {"X": "u0"})}
    assert read_gds.same_wiring(copied(lost, random.Random(1)), chip, PINS)[0]


def test_an_open_supply_pin_is_noticed_whatever_the_netlist_names():
    """OpenROAD's netlist does not name a pin that hangs on nothing, so the two chips can be the same without supply."""
    library = {"buf": (["A", "X", "VDD", "VSS"], []), "RAM": (["A<0>", "VDD!", "VDDARRAY!", "VSS!"], [])}
    good = {"b": ("buf", {"A": "a", "X": "n", "VDD": "VPWR", "VSS": "VGND"}),
            "m": ("RAM", {"A<0>": "n", "VDD!": "VPWR", "VDDARRAY!": "VPWR", "VSS!": "VGND"})}
    assert not read_gds.unpowered(good, library)
    for cell, (kind, pins) in good.items():
        for pin in [p for p in pins if p.startswith("V")]:
            rest = {p: n for p, n in pins.items() if p != pin}
            for wrong in (rest, rest | {pin: "$9"}, rest | {pin: "VGND" if pins[pin] == "VPWR" else "VPWR"}):
                found = read_gds.unpowered(good | {cell: (kind, wrong)}, library)
                assert len(found) == 1 and pin in found[0] and cell in found[0]


def test_two_pins_with_one_name_on_two_nets():
    """The second must not hide that the first is open."""
    spice = ".SUBCKT RAM A VSS! VSS!\n.ENDS\n.SUBCKT " + read_gds.TOP + " a VGND\nX$1 a {} VGND RAM\n.ENDS\n"
    assert not read_gds.placed(spice.format("VGND"))[1]
    assert read_gds.placed(spice.format("$7"))[1]
