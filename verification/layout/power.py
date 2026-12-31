#!/usr/bin/env python3
"""Is the power grid connected, and does it reach the macros, in the layout of a hardening run?

Written by Claude; README.md in this folder says what this shows and what it does not.

    python verification/layout/power.py --run 52049223986    # a run of gds.yaml, fetched with gh
    python verification/layout/power.py --folder FOLDER      # its artifact GDS_logs, unpacked by hand,
                                                             # or the folder runs/wokwi of a local run

It needs docker, and gh for --run. The checks run in the LibreLane image of the version that
made the layout (resolved.json of the run names it), so OpenROAD is the one of the run.
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
WANTED = ("final/odb/", "final/gds/", "final/metrics.json", "resolved.json", "magic-drc/reports/drc.magic.rpt")


def fetch(run, folder):
    """Download the artifact GDS_logs of one run of gds.yaml and unpack the files this check reads."""
    def gh(path, out=subprocess.PIPE):
        return subprocess.run(["gh", "api", f"repos/{{owner}}/{{repo}}/actions/{path}"], check=True, stdout=out).stdout
    number = next((a["id"] for a in json.loads(gh(f"runs/{run}/artifacts?per_page=100"))["artifacts"]
                   if a["name"] == "GDS_logs" and not a["expired"]), None)
    if number is None:
        sys.exit(f"run {run} has no artifact GDS_logs: is it a finished run of gds.yaml, less than 90 days old?")
    with open(folder / "GDS_logs.zip", "w+b") as f:
        gh(f"artifacts/{number}/zip", f)
        with zipfile.ZipFile(f) as z:
            z.extractall(folder, [n for n in z.namelist() if any(w in n for w in WANTED) and "/tmp/" not in n])
    (folder / "GDS_logs.zip").unlink()


def one(folder, pattern):
    """The one file below folder that matches, taken from the folder `final` of the run."""
    found = sorted(p for p in folder.rglob(pattern) if "final" in p.parts or pattern == "resolved.json")
    found = [p for p in found if len(p.parts) == min(len(q.parts) for q in found)]
    if len(found) != 1:
        sys.exit(f"expected one {pattern} below {folder}, found {len(found)}")
    return found[0]


def check(folder, work, image=None, fault=None, quiet=False, magic=None):
    """Run the three steps; return (nets as the views are, nets with the empty rectangles opened, facts)."""
    odb, gds = one(folder, "final/odb/*.odb"), one(folder, "final/gds/*.gds")
    version = json.loads(one(folder, "resolved.json").read_text())["meta"]["librelane_version"]
    image = image or f"ghcr.io/librelane/librelane:{version}"

    def inside(command, **env):
        mounts = [f"{HERE}:/check:ro", f"{odb.parent}:/odb:ro", f"{gds.parent}:/gds:ro", f"{work}:/work"]
        args = ["docker", "run", "--rm", *(a for m in mounts for a in ("-v", m)),
                *(a for k, v in env.items() for a in ("-e", f"{k}={v}")), "-e", f"LAYOUT_DB=/odb/{odb.name}", image, *command]
        done = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        (work / "log.txt").open("a").write(done.stdout)
        if done.returncode:
            sys.exit(f"{' '.join(command)} failed:\n{done.stdout[-3000:]}")
        return done.stdout

    openroad = ["openroad", "-exit", "-no_splash", "-python", "/check/grid.py"]
    inside(openroad, LAYOUT_STEP="list", LAYOUT_OUT="/work/list.json")
    listed = json.loads((work / "list.json").read_text())
    said = inside(["python3", "/check/strips.py", "/work/list.json", f"/gds/{gds.name}", "/work/empty.json"])
    if not quiet:
        print(said, end="")
    inside(openroad, LAYOUT_STEP="check", LAYOUT_OUT="/work/as_is.json")
    extra = {"LAYOUT_FAULT": fault} if fault else {}
    inside(openroad, LAYOUT_STEP="check", LAYOUT_OPEN="/work/empty.json", LAYOUT_OUT="/work/opened.json", **extra)
    as_is, opened = (json.loads((work / f"{n}.json").read_text()) for n in ("as_is", "opened"))
    metrics = json.loads(one(folder, "final/metrics.json").read_text())
    facts = {"image": image, "layout": odb.name, "nets": listed["nets"], "grid_layers": listed["grid_layers"],
             "macros": listed["instances"], "opened": opened["opened"], "fault": opened.get("fault"),
             "lvs_errors": metrics.get("design__lvs_error__count")}
    reports = [magic] if magic else sorted(folder.rglob("*magic-drc/reports/drc.magic.rpt"))
    facts["markers"] = markers(reports[0], listed["boxes"], listed["dbu_per_micron"]) if reports else None
    facts["found"] = as_is["found"]
    facts["pins"] = opened["pins"]
    return as_is["nets"], opened["nets"], facts


def markers(report, boxes, per_micron):
    """Magic's DRC markers: (all, those not wholly inside a macro, the first few of those).

    The competition page lets Magic's DRC be non-fatal "as long as the markers are all inside
    the macro". The report gives each marker as a rectangle in micrometres under its rule.
    """
    boxes = [tuple(v / per_micron for v in box[1:]) for box in boxes]
    total, outside, rule = 0, [], "?"
    for line in report.read_text().splitlines():
        m = re.fullmatch(r"\s*(-?[\d.]+)um (-?[\d.]+)um (-?[\d.]+)um (-?[\d.]+)um\s*", line)
        if m:
            x0, y0, x1, y1 = map(float, m.groups())
            total += 1
            if not any(b[0] - 0.001 <= x0 and x1 <= b[2] + 0.001 and b[1] - 0.001 <= y0 and y1 <= b[3] + 0.001 for b in boxes):
                outside.append(f"{rule}: {x0} {y0} {x1} {y1}")
        elif line.strip() and not line.startswith("-"):
            rule = line.strip()
    return total, len(outside), outside[:5]


def pins_good(rows):
    """Every supply pin of every macro has a net, a wire of that net on it, and no wire of another power net."""
    return all(row["net"] and row["own"] > 0 and row["other"] == 0 for row in rows)


def pin_lines(rows):
    """One line for each kind of macro and pin: the least over its instances."""
    kinds = {}
    for row in rows:
        kinds.setdefault((row["macro"], row["pin"]), []).append(row)
    for (macro, pin), group in sorted(kinds.items()):
        worst = min(group, key=lambda row: row["own"])
        crossed = sum(row["other"] for row in group)
        yield (f"    {macro} {pin}: on {worst['net'] or 'NO NET'}, at least {worst['own']} of {worst['shapes']} pin shapes "
               f"under a wire of that net, {crossed} under a wire of another power net ({len(group)} instances)")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", help="a run of gds.yaml, the last number in its address")
    source.add_argument("--folder", type=pathlib.Path, help="the artifact GDS_logs unpacked, or runs/wokwi of a local run")
    parser.add_argument("--image", help="the image to run OpenROAD and KLayout from, in place of the run's own LibreLane version")
    parser.add_argument("--magic-report", type=pathlib.Path, help="drc.magic.rpt of a run of Magic's DRC on this layout, "
                        "when it is not in the folder")
    parser.add_argument("--summary", type=pathlib.Path, help="append the result as a line of Markdown to this file")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=pathlib.Path.cwd()) as tmp:
        tmp = pathlib.Path(tmp)
        tmp.chmod(0o777)
        folder = args.folder
        if args.run:
            folder = tmp / "run"
            folder.mkdir()
            fetch(args.run, folder)
        work = tmp / "work"
        work.mkdir()
        work.chmod(0o777)
        as_is, opened, facts = check(folder.resolve(), work, args.image, magic=args.magic_report)
    words = lambda nets: ", ".join(f"{n} {'connected' if ok else 'NOT connected'}" for n, ok in nets.items())
    print(f"layout {facts['layout']}, checked with {facts['image']}")
    print(f"power grid on {' and '.join(facts['grid_layers'])}, {facts['macros']} macros")
    print(f"with the macro views as they are:           {words(as_is)}"
          f"   ({', '.join(f'{k} entries for {n}' for n, k in facts['found'].items() if k) or 'nothing reported'})")
    print(f"with the rectangles without metal opened:   {words(opened)}"
          f"   ({', '.join(f'{k} in {m}' for m, k in facts['opened'].items()) or 'none to open'})")
    print("supply pins of the macros, counted in the layout:" if facts["pins"] else "no macro has a supply pin")
    print("\n".join(pin_lines(facts["pins"])))
    print(f"LVS errors in the run's own metrics: {facts['lvs_errors']}")
    if facts["markers"] is None:
        magic = "Magic's DRC did not run on this layout, so where its markers lie is not checked"
    else:
        total, out, first = facts["markers"]
        magic = f"Magic's DRC: {total} markers, {out} of them not inside a macro"
        if first:
            magic += "\n    " + "\n    ".join(first)
    print(magic)
    good = (bool(opened) and all(opened.values()) and pins_good(facts["pins"]) and facts["lvs_errors"] == 0
            and (facts["markers"] is None or facts["markers"][1] == 0))
    if all(as_is.values()) and facts["macros"]:
        print("note: the grid is connected with the views as they are, so RUN_IRDROP_REPORT can be switched on again")
    verdict = ("the power grid is connected and reaches every supply pin of the macros" if good
               else "NOT shown: see the lines above")
    print(verdict)
    if args.summary:
        with args.summary.open("a") as f:
            f.write(f"**Power grid of {args.run or facts['layout']}: {verdict}.** As the views are: {words(as_is)}. "
                    f"With {sum(facts['opened'].values())} blocked rectangles without metal opened: {words(opened)}. "
                    f"Supply pins of the macros: {'all under a wire of their net' if pins_good(facts['pins']) else 'NOT all fed'}. "
                    f"LVS errors: {facts['lvs_errors']}. {magic.splitlines()[0]}.\n")
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    main()
