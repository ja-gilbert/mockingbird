#!/usr/bin/env python3
"""Is the finished GDS file the netlist, and with it src/? Read back from the GDS alone.

Written by Claude (docs/ai-use.md); README.md in this folder says what this shows and what it does not.

    python verification/gds/read_gds.py --run 52904968403     # a run of gds.yaml, fetched with gh
    python verification/gds/read_gds.py --folder FOLDER       # its artifacts GDS_logs and tt_submission,
                                                              # both unpacked below this folder

Needs docker, gh for --run, and yosys with yosys-abc for the last step. KLayout is taken from the LibreLane
image of the version that the run names. Exit code 0 means that every step holds.

    1 files    the GDS that is submitted is the run's GDS, and so is the netlist
    2 shapes   KLayout's GDS, Magic's GDS and the OASIS file have the same shapes on every layer
    3 macros   each memory macro in the GDS is the kit's own, shape by shape and label by label
    4 cells    the GDS holds as many cells of each kind as the netlist, and its labels are the chip's pins
    5 circuit  the transistors and wires that IHP's own LVS rules find in the GDS are those of the netlist
    6 proof    the signals found in 5 are written as Verilog and ../netlist/prove.py proves that they are src/
"""
import argparse
import collections
import functools
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "netlist"))
import prove                                                                            # noqa: E402

TOP = prove.TOP
KIT = "https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{}/{}"
RULES = "ihp-sg13cmos5l/libs.tech/klayout/tech/lvs/sg13cmos5l.lvs"
CELLS = "ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/cdl/sg13cmos5l_stdcell.cdl"
MACRO = "ihp-sg13g2/libs.ref/sg13g2_sram/{1}/{0}.{1}"           # gds or cdl; ihp-sg13cmos5l has links to these
WANTED = ("final/gds/", "final/mag_gds/", "final/pnl/", "final/nl/", "resolved.json")
SUPPLY = {"VDD": "VPWR", "VSS": "VGND", "VDD!": "VPWR", "VDDARRAY!": "VPWR", "VSS!": "VGND"}
CELL = re.compile(r"^ (\w+) (\\\S+ |\w+) \((\s*\..*?)\);", re.M | re.S)
PIN = re.compile(r"\.(\\\S+ |\w+)\s*\((\{.*?\}|[^(){}]*)\)", re.S)


class Differs(Exception):
    """With the reason."""


# ---- files
def fetch(run, folder):
    """The artifacts GDS_logs and tt_submission of one run of gds.yaml."""
    prove.fetch(run, folder)
    (folder / "tt_submission.zip").unlink()
    gh = lambda path, **k: subprocess.run(                                              # noqa: E731
        ["gh", "api", f"repos/{{owner}}/{{repo}}/actions/{path}"], cwd=prove.REPO, check=True, **k).stdout
    found = json.loads(gh(f"runs/{run}/artifacts?per_page=100", stdout=subprocess.PIPE))["artifacts"]
    number = next((a["id"] for a in found if a["name"] == "GDS_logs" and not a["expired"]), None)
    if number is None:
        sys.exit(f"run {run} has no artifact GDS_logs: is it a finished run of gds.yaml, less than 90 days old?")
    with open(folder / "GDS_logs.zip", "w+b") as f:
        gh(f"artifacts/{number}/zip", stdout=f)
        with zipfile.ZipFile(f) as z:
            z.extractall(folder, [n for n in z.namelist() if any(w in n for w in WANTED) and "/tmp/" not in n])
    (folder / "GDS_logs.zip").unlink()


def one(folder, pattern):
    found = sorted(folder.rglob(pattern))
    if len(found) != 1:
        sys.exit(f"expected one {pattern} below {folder}, found {len(found)}")
    return found[0]


def kit(commit, path, folder):
    """One file of the process kit at the commit that the chip was hardened with. -> the file below folder"""
    file = folder / path
    if not file.exists():
        with urllib.request.urlopen(KIT.format(commit, path)) as page:
            content = page.read()
        link = content.decode("latin1")
        if len(link) < 200 and "\n" not in link and link.startswith("../"):             # the repository has a link here
            there = (folder / path).parent.joinpath(link).resolve().relative_to(folder.resolve())
            content = kit(commit, str(there), folder).read_bytes()
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
    return file


def rules(commit, folder):
    """IHP's LVS rules for KLayout: the file and all that it includes."""
    todo, done = [RULES], set()
    while todo:
        path = todo.pop()
        if path not in done:
            done.add(path)
            text = kit(commit, path, folder).read_text()
            todo += [str(Path(path).parent / name) for name in re.findall(r"^\s*# %include (\S+)", text, re.M)]
    return folder / RULES


# ---- the two circuits, as SPICE
def subcircuits(text):
    """{name: (ports, lines)} of a file in SPICE or CDL."""
    text = re.sub(r"\n\+", " ", text)
    return {m[1]: (m[2].split(), [x for x in m[3].split("\n") if x and x[0] != "*"])
            for m in re.finditer(r"^\.SUBCKT[ \t]+(\S+)(.*)\n((?:.*\n)*?)\.ENDS", text, re.M)}


def parse(netlist):
    """A Verilog netlist as OpenROAD writes it. -> the ports [(direction, width or 0, name)], the cells
    {instance: (kind, {pin: net})}. The pins of a bus are called pin[3]."""
    body = netlist[netlist.index(";") + 1:]
    if re.search(r"^ *assign ", body, re.M):
        raise Differs("the netlist has an assign statement, which this program does not read")
    ports = [(d, int(high) + 1 if high else 0, name) for d, high, name in
             re.findall(r"^ (input|output|inout) (?:\[(\d+):0\] )?(\w+);", body, re.M)]
    found = {}
    for m in CELL.finditer(body):
        pins = {}
        for pin, nets in PIN.findall(m[3]):
            pin, nets = pin.strip().lstrip("\\"), [n.strip().lstrip("\\") for n in nets.strip().strip("{}").split(",")]
            pins |= {pin: nets[0]} if len(nets) == 1 else {f"{pin}[{len(nets) - 1 - k}]": n for k, n in enumerate(nets)}
        found[m[2].strip().lstrip("\\")] = m[1], pins
    return ports, found


def bits(ports):
    return [f"{name}[{k}]" if width else name for _, width, name in ports for k in range(width or 1)]


def signals(found):
    """The same cells without their supply pins. A cell that has nothing else (fill and decoupling capacitors, which
    the netlist without supply pins does not name) is left out."""
    only = {name: (kind, {p: n for p, n in pins.items() if p not in SUPPLY}) for name, (kind, pins) in found.items()}
    return {name: cell for name, cell in only.items() if cell[1]}


def reference(ports, found, library, boxes):
    """The netlist in SPICE. library: the kit's subcircuits. boxes: {macro: its ports}. Cells without a transistor
    (fill) are left out on both sides; step 4 counts them."""
    lines, loose = [], 0
    for name, (p, devices) in library.items():
        if devices:
            lines += [f".SUBCKT {name} {' '.join(p)}", *devices, ".ENDS"]
    for name, p in boxes.items():
        lines += [f".SUBCKT {name} {' '.join(p)}", ".ENDS"]
    lines.append(f".SUBCKT {TOP} {' '.join(bits(ports))}")
    for name, (kind, pins) in found.items():
        if kind in library and not library[kind][1]:
            continue
        # a pin called A<0> in the kit is A[0] in Verilog
        row, left = [], {p: n for p, n in pins.items()}
        for p in boxes.get(kind) or library[kind][0]:
            net = left.pop(p.replace("<", "[").replace(">", "]"), None) or ""
            loose += not net
            row.append(net or f"no_net_{loose}")
        if left:
            raise Differs(f"{name}: the kit's {kind} has no pin {sorted(left)[0]}")
        lines.append(f"X{name} {' '.join(row)} {kind}")
    return "\n".join([*lines, ".ENDS", ""])


def layout_side(text, library):
    """The circuit that the rules found in the GDS, without the insides of the macros. -> SPICE, {macro: its ports}"""
    found, lines, boxes = subcircuits(text), [], {}
    for name, (ports, body) in found.items():
        if name.startswith("RM_"):
            boxes[name], body = ports, []
        elif not (name == TOP or name in library):
            continue
        lines += [f".SUBCKT {name} {' '.join(ports)}", *body, ".ENDS"]
    return "\n".join([*lines, ""]), boxes


def unpowered(cells, library):
    """The supply pins that do not hang on their supply. Which pins a cell has is the kit's word and not the netlist's:
    OpenROAD does not name a pin that hangs on nothing, and same_wiring() leaves out a pin that is open on both sides."""
    return [f"{p} of {name}, a {kind}, is {'on ' + pins[p] if p in pins else 'missing'} and not on {SUPPLY[p]}"
            for name, (kind, pins) in cells.items() for p in library[kind][0] if p in SUPPLY and pins.get(p) != SUPPLY[p]]


def same_wiring(layout, netlist, pins):
    """Are two chips the same cells with the same wires? This is the check that counts for the wiring between the cells.
    KLayout's comparer is not enough for it: it calls two chips equal in which two address wires of a macro are swapped.

    layout, netlist: {name: (kind, {pin: net})}. pins: the names of the chip's pins, which are names of nets on both
    sides. Starting from them, two nets become partners if no other net on either side is connected in the same way.
    Then every net of the layout is called what its partner is called, and the two have to be the same list of cells. As
    no two nets have one partner, that shows that the two are the same, however the partners were found.
    A pin that nothing else is connected to is left out on both sides, because the rules leave it out of what they find
    in the GDS if it is open wherever that cell stands. So a supply pin that is open on both sides is not noticed here;
    unpowered() is for that.
    -> [what differs], {net: net}, {cell of the layout: cell of the netlist}"""
    def connected(cells):
        count = collections.Counter(pins)
        count.update(net for _, around in cells.values() for net in around.values())
        return {name: (kind, {p: n for p, n in around.items() if count[n] > 1}) for name, (kind, around) in cells.items()}, count
    (layout, here), (netlist, there) = connected(layout), connected(netlist)
    pairs = {p: p for p in pins if here[p] + there[p] > 2}
    taken = set(pairs)

    def open_nets(cells, known):
        """{what is around a net: [nets]} for the nets that have no partner yet"""
        around = collections.defaultdict(list)
        for kind, pins in cells.values():
            if any(net not in known for net in pins.values()):
                seen = (kind, *sorted((p, known[n]) for p, n in pins.items() if n in known))
                for pin, net in pins.items():
                    if net not in known:
                        around[net].append((pin, seen))
        groups = collections.defaultdict(list)
        for net, places in around.items():
            groups[tuple(sorted(places))].append(net)
        return groups
    while True:
        a, b = open_nets(layout, pairs), open_nets(netlist, {n: n for n in taken})
        new = {x[0]: b[k][0] for k, x in a.items() if len(x) == 1 and len(b.get(k, ())) == 1}
        if not new:                 # several that look alike, such as two gates side by side that drive nothing: take one
            new = next(({x[0]: b[k][0]} for k, x in a.items() if len(x) == len(b.get(k, ()))), None)
        if not new:
            break
        pairs |= new
        taken |= set(new.values())
    named = lambda cell, known: (cell[0], *sorted((p, known(n)) for p, n in cell[1].items()))       # noqa: E731
    left = collections.defaultdict(list)
    for name, cell in netlist.items():
        left[named(cell, str)].append(name)
    differ, cells = [], {}
    for name, cell in layout.items():
        twins = left.get(named(cell, lambda n: pairs.get(n, f"net {n} of the GDS")))
        if twins:
            cells[name] = twins.pop()
        else:
            differ.append(f"no cell of the netlist is wired like {name}, a {cell[0]} of the GDS")
    differ += [f"no cell of the GDS is wired like {name}, a {netlist[name][0]}" for names in left.values() for name in names]
    return differ, pairs, cells


def placed(text):
    """The cells of the chip in a circuit in SPICE. -> {name: (kind, {pin: net})}, [lines that are not a cell]"""
    found, cells, others = subcircuits(text.replace("\\", "")), {}, []
    for line in found[TOP][1]:
        name, *nets = line.split()
        if name[0] == "X" and nets[-1] in found:
            pins = list(zip(found[nets[-1]][0], nets[:-1], strict=True))
            cells[name[1:]] = nets[-1], dict(pins)
            if len(set(pins)) > len(cells[name[1:]][1]):
                others.append(f"two pins with one name on two nets: {line}")
        else:
            others.append(line)
    return cells, others


def as_verilog(cells, ports, pairs, names, declared):
    """The signals from the GDS as a netlist in Verilog, without the supplies: for the proof every cell is powered. Nets and macros get the name of their partner in the run's
    netlist where there is one. prove.py takes names for hints, except those of the chip's pins, which here come from
    the labels in the GDS, and those of the macros.
    cells, pairs, names: as from same_wiring(). declared: {macro: {pin: its width}}"""
    labelled = set(bits(ports))

    def net(name):
        if name in SUPPLY.values():
            return "1'b1" if name == "VPWR" else "1'b0"
        if name in labelled:
            return name
        other = pairs.get(name, "")
        return f"\\{f'net_{name}' if other in labelled or not other else other} "     # cells are called $5 too
    out = [f"module {TOP} ({', '.join(n for _, _, n in ports if n not in SUPPLY.values())});"]
    out += [f" {d} {f'[{w - 1}:0] ' if w else ''}{n};" for d, w, n in ports if n not in SUPPLY.values()]
    inner = {net(n) for _, pins in cells.values() for p, n in pins.items() if p not in SUPPLY}
    out += [f" wire {n};" for n in sorted(inner) if n[0] == "\\"]
    for name, (kind, pins) in cells.items():
        row = {p: net(n) for p, n in pins.items() if p not in SUPPLY}
        if not row or "antenna" in kind:                        # a capacitor, or a diode
            continue
        if kind in declared:
            wire = lambda pin, k: row.get(f"{pin}<{k}>", f"\\open_{name}_{pin}_{k} ")    # noqa: B023, E731
            row = {pin: row.get(pin, "") if width == 1 else "{" + ", ".join(wire(pin, k) for k in reversed(range(width))) + "}"
                   for pin, width in declared[kind].items()}
            name = names.get(name, name)
        out.append(f" {kind} \\{name}  ({', '.join(f'.{p}({n})' for p, n in row.items())});")
    return "\n".join([*out, "endmodule", ""])


def macro_pins(src):
    """{macro: {pin: its width}} from the declarations in src/."""
    out = {}
    for file in prove.black_boxes(src)[0]:
        for m in re.finditer(r"module\s+(RM_\w+)\s*\((.*?)\);", file.read_text(), re.S):
            out[m[1]] = {name: int(high) + 1 if high else 1 for high, name in
                         re.findall(r"(?:input|output)\s+(?:wire\s+)?(?:\[(\d+):0\]\s*)?(\w+)", m[2])}
    return out


# ---- the steps
class Check:
    def __init__(self, folder, work, src, image=None):
        self.work, self.src = work, src
        self.submitted = next(folder.rglob(f"tt_submission/{TOP}.gds"))
        self.run = {k: one(folder, f"final/{k}/*") for k in ("gds", "mag_gds", "pnl", "nl")}
        self.pdk, self.commit = (json.loads((self.submitted.parent / f"{n}.json").read_text()) for n in ("pdk", "commit_id"))
        self.pdk = self.pdk["PDK_VERSION"]
        version = json.loads(one(folder, "wokwi/resolved.json").read_text())["meta"]["librelane_version"]
        self.image = image or f"ghcr.io/librelane/librelane:{version}"
        self.kit = work / "kit"
        self.library = subcircuits(kit(self.pdk, CELLS, self.kit).read_text())
        self.ports, self.cells = parse(self.run["pnl"].read_text())
        self.macro_names = sorted({kind for kind, _ in self.cells.values() if kind.startswith("RM_")})
        # of a macro's circuit only the list of its pins is used
        self.library_and_macros = self.library | {name: (subcircuits(kit(self.pdk, MACRO.format(name, "cdl"), self.kit).read_text())
                                                         [name][0], []) for name in self.macro_names}

    def inside(self, *command, name=None):
        """Run a command in the image. Files are named relative to the folder work."""
        done = subprocess.run(["docker", "run", "--rm", "-v", f"{HERE}:/check:ro", "-v", f"{self.work}:/work", "-w", "/work",
                               self.image, *map(str, command)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if name:
            (self.work / f"{name}.out").write_text(done.stdout)
        if done.returncode:
            sys.exit(f"{' '.join(map(str, command))[:200]} failed:\n{done.stdout[-3000:]}")
        return done.stdout

    def klayout(self, *command):
        return json.loads(self.inside("python3", "/check/inside.py", *command).strip().splitlines()[-1])

    def files(self):
        """Steps 1 to 4 for the run's files. -> [what is wrong]; prints what holds."""
        wrong = []

        def step(number, name, holds, bad):
            print(f"{number} {name:8} {'NO: ' + '; '.join(bad[:5]) if bad else holds}", flush=True)
            wrong.extend(bad)
        bad = []
        if self.submitted.read_bytes() != self.run["gds"].read_bytes():
            bad.append("the submitted GDS is not the run's")
        if self.submitted.with_suffix(".v").read_bytes() != self.run["nl"].read_bytes():
            bad.append("the submitted netlist is not the run's")
        if signals(parse(self.run["nl"].read_text())[1]) != signals(self.cells):
            bad.append("the netlist with supply pins has other cells or wires than the one without")
        bad += unpowered(self.cells, self.library_and_macros)
        step(1, "files", "the submitted GDS and netlist are the run's own, byte for byte", bad)

        names = {"chip.gds": self.submitted, "magic.gds": self.run["mag_gds"], "chip.oas": self.submitted.with_suffix(".oas")}
        for name, file in names.items():
            (self.work / name).write_bytes(file.read_bytes())
        found = self.klayout("shapes", *names)
        step(2, "shapes", "; ".join(f"{n}: {r['layers']} layers, no difference ({r['labels'][1]} labels, {r['labels'][0]} in "
                                    "chip.gds)" for n, r in found.items()),
             [f"{n}: {d}" for n, r in found.items() for d in r["differ"]])

        kinds = collections.Counter(kind for kind, _ in self.cells.values())
        for name in self.macro_names:
            (self.work / f"{name}.gds").write_bytes(kit(self.pdk, MACRO.format(name, "gds"), self.kit).read_bytes())
        step(3, "macros", f"{', '.join(self.macro_names) or 'none'}: the kit's own shapes and labels", self.macros("chip.gds"))
        step(4, "cells", f"{kinds.total()} cells of {len(kinds)} kinds, as in the netlist; the labels are the chip's "
             f"{len(bits(self.ports))} pins", self.count("chip.gds", kinds))
        return wrong

    def macros(self, gds):
        found = self.klayout("macros", gds, *(f"{b}.gds" for b in self.macro_names)) if self.macro_names else {}
        return [f"{n}: {d}" for n, differ in found.items() for d in differ]

    def count(self, gds, kinds):
        found = self.klayout("cells", gds)
        here = {n: c for n, c in found["cells"].items() if not n.startswith("VIA_")}
        bad = [f"{here.get(k, 0)} {k} in the GDS, {kinds.get(k, 0)} in the netlist" for k in sorted(here.keys() | kinds.keys())
               if here.get(k, 0) != kinds.get(k, 0)]
        pins = sorted(bits(self.ports))
        return bad + ([] if found["labels"] == pins else [f"labels {sorted(set(found['labels']) ^ set(pins))[:5]}"])

    def circuit(self, gds, name):
        """Step 5 for one GDS. -> the result of the comparison"""
        rules(self.pdk, self.kit)
        # IHP's rules lay aside the cells that the netlist does not name, so they get it too. Their own comparison is not
        # used: it wants the macros' insides. For the macros' ports here any order will do.
        macros = {}
        for macro in self.macro_names:
            pins = {p: None for kind, around in self.cells.values() if kind == macro for p in around}
            pins |= {p: None for p in self.library_and_macros[macro][0] if p in SUPPLY}
            macros[macro] = [p.replace("[", "<").replace("]", ">") for p in pins]
        (self.work / f"{name}.netlist.cir").write_text(reference(self.ports, self.cells, self.library, macros))
        options = {"input": gds, "schematic": f"{name}.netlist.cir", "topcell": TOP, "report": f"{name}.lvsdb", "log": f"{name}.rules.log",
                   "target_netlist": f"{name}.found.cir", "run_mode": "deep", "disable_tap_extraction": "true"}
        self.inside("klayout", "-b", "-r", f"kit/{RULES}", *(x for k, v in options.items() for x in ("-rd", f"{k}=" + (
            v if k in ("topcell", "run_mode", "disable_tap_extraction") else f"/work/{v}"))), name=f"{name}.rules")
        layout, _ = layout_side((self.work / f"{name}.found.cir").read_text(), self.library)
        (self.work / f"{name}.layout.cir").write_text(layout)
        (mine, loose), (theirs, _) = (placed((self.work / f"{name}.{side}.cir").read_text()) for side in ("layout", "netlist"))
        differ = [f"outside the cells of the kit the GDS has {line}" for line in loose] + unpowered(mine, self.library_and_macros)
        found, pairs, names = same_wiring(mine, theirs, bits(self.ports))
        # The transistors inside the cells are KLayout's part. It compares the wiring between the cells too.
        inside = self.klayout("compare", f"{name}.layout.cir", f"{name}.netlist.cir")
        return {"differ": differ + found + inside["differ"], "wiring": differ + found, "matched": inside["matched"],
                "cells": mine, "pairs": pairs, "names": names}

    def proof(self, result, name, say=print):
        """Step 6. -> None, or why not"""
        text = as_verilog(result["cells"], self.ports, result["pairs"], result["names"], macro_pins(self.src))
        file, folder = self.work / f"{name}.v", self.work / f"{name}.proof"
        file.write_text(text)
        folder.mkdir(exist_ok=True)
        try:
            prove.prove(rtl_graph(self.src, self.work), prove.netlist_graph(file, self.pdk, folder, self.src), folder, say)
        except prove.NotProven as reason:
            return str(reason)
        return None


@functools.cache
def rtl_graph(src, work):
    folder = work / "rtl"
    folder.mkdir()
    return prove.rtl_graph(src, folder)


def start(a, work):
    """The files for a Check, by the arguments --run or --folder."""
    folder = a.folder
    if a.run:
        folder = work / "run"
        folder.mkdir()
        fetch(a.run, folder)
    return Check(folder.resolve(), work, a.src.resolve(), a.image)


def arguments(doc):
    ap = argparse.ArgumentParser(description=doc.split("\n\n")[0])
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", type=int, help="number of a finished run of gds.yaml; gh fetches its files")
    source.add_argument("--folder", type=Path, help="folder with the unpacked artifacts GDS_logs and tt_submission of such a run")
    ap.add_argument("--src", type=Path, default=prove.REPO / "src", help="folder with the RTL of that run (default: src/ here)")
    ap.add_argument("--image", help="the image to take KLayout from, in place of the run's own LibreLane version")
    ap.add_argument("--keep", type=Path, help="folder for the files in between (default: a temporary one)")
    return ap


def main():
    ap = arguments(__doc__)
    ap.add_argument("--summary", type=Path, help="append the result as a line of Markdown to this file")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="read_gds-", ignore_cleanup_errors=True) as tmp:
        work = (a.keep or Path(tmp)).resolve()
        work.mkdir(parents=True, exist_ok=True)
        work.chmod(0o777)
        check = start(a, work)
        print(f"GDS of commit {check.commit['commit'][:7]}, {check.commit['workflow_url']}, read with {check.image}", flush=True)
        t = time.time()
        wrong = check.files()
        result = check.circuit("chip.gds", "chip")
        wrong += result["differ"]
        kinds = len([c for c in result["matched"] if c.startswith("SG13CMOS5L_")])
        holds = f"{kinds} kinds of cell have the kit's transistors, and {len(result['cells'])} cells are wired as in the netlist"
        print(f"5 circuit  {'NO: ' + '; '.join(result['differ'][:5]) if result['differ'] else holds} ({time.time() - t:.0f} s)", flush=True)
        reason = check.proof(result, "chip", lambda line: print(f"           {line}", flush=True))
        wrong += [reason] if reason else []
        print(f"6 proof    {'NO: ' + reason if reason else 'the wiring in the GDS is src/ in gates'}", flush=True)
    verdict = "NOT shown, see above" if wrong else "the GDS is the netlist, and src/ in gates"
    print(verdict)
    if a.summary:
        with a.summary.open("a") as f:
            f.write(f"**GDS of {a.run or 'the folder'} read back: {verdict}.** {len(check.cells)} cells.\n")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
