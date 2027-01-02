#!/usr/bin/env python3
"""Builds the playground: one HTML file with the chip in it. Written by Claude;
see docs/ai-use.md.

    python playground/build.py              # everything, into playground/dist/index.html
    python playground/build.py --page       # the page only, around the chip that was built last

Needs Verilator, Emscripten (both in Ubuntu 24.04: apt-get install verilator
emscripten) and Node with `npm ci` run in playground/.

The chip is compiled from the files info.yaml lists, which is what goes to the
foundry. The one file left out is sram_bb.v, the empty declaration of the
memory macro: chip/sram.v is in its place, around IHP's own model of the macro
in test/sram_model. A comment at the top of the page names the commit of the
chip and the commit of the page, because --page leaves the chip as it was.
"""
import argparse
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK, WEB, DIST = HERE / "build", HERE / "web", HERE / "dist"
TOP = "tt_um_ja_gilbert_mockingbird"


def run(*command, **more):
    subprocess.run([str(word) for word in command], check=True, **more)


def commit():
    return subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, check=True, capture_output=True,
                          text=True).stdout.strip()


def sources():
    """The chip's Verilog, as info.yaml has it."""
    listed = re.search(r"^ +source_files:\n((?: +- .*\n)+)", (ROOT / "info.yaml").read_text(), re.M).group(1)
    return [ROOT / "src" / name for name in re.findall(r'"(.+?)"', listed) if name != "sram_bb.v"]


def macros():
    """IHP's models, without the wrapper that chip/sram.v replaces."""
    return [path for path in sorted((ROOT / "test/sram_model").glob("*.v")) if "256x16" not in path.name]


def chip():
    WORK.mkdir(exist_ok=True)
    for old in WORK.glob("*"):
        old.unlink()
    run("verilator", "--cc", "-O3", "--noassert", "--no-timing", "--x-assign", "fast", "-Wno-fatal", "-Wno-lint",
        "-Wno-style", "-DSIM", "-DFUNCTIONAL", "--top-module", TOP, "--prefix", "Vchip", "-Mdir", WORK,
        HERE / "chip/public.vlt", *sources(), HERE / "chip/sram.v", *macros(), stderr=subprocess.DEVNULL)
    include = Path(subprocess.run(["verilator", "--getenv", "VERILATOR_ROOT"], check=True, capture_output=True,
                                  text=True).stdout.strip()) / "include"
    run("em++", "-O3", "-flto", "-fno-exceptions", "-include", "stdint.h", "-DVL_IGNORE_UNKNOWN_ARCH",
        f"-I{WORK}", f"-I{include}", f"-I{include}/vltstd", HERE / "chip/harness.cc", *sorted(WORK.glob("*.cpp")),
        include / "verilated.cpp", include / "verilated_threads.cpp", "--no-entry", "-sSTANDALONE_WASM=1",
        "-sERROR_ON_UNDEFINED_SYMBOLS=0", "-sTOTAL_MEMORY=4194304", "-sTOTAL_STACK=262144", "-Wno-undefined",
        "-o", WEB / "chip.wasm")
    (WORK / "chip.commit").write_text(commit())


def page():
    DIST.mkdir(exist_ok=True)
    esbuild = [HERE / "node_modules/.bin/esbuild", "--bundle", "--log-level=warning"]
    run(*esbuild, WEB / "main.js", "--format=esm", "--target=es2022", "--loader:.s=text", "--loader:.wasm=binary",
        f"--outfile={WORK / 'page.js'}")
    run(*esbuild, WEB / "style.css", "--loader:.woff2=dataurl", f"--outfile={WORK / 'page.css'}")
    html = (WEB / "index.html").read_text()
    script = (WORK / "page.js").read_text().replace("</script", "<\\/script")
    for tag, inside in (('<link rel="stylesheet" href="style.css">', f"<style>\n{(WORK / 'page.css').read_text()}</style>"),
                        ('<script type="module" src="main.js"></script>', f'<script type="module">\n{script}</script>')):
        assert html.count(tag) == 1, tag
        html = html.replace(tag, inside)
    note = ("<!-- Built by playground/build.py of https://github.com/ja-gilbert/mockingbird: the chip at "
            f"{(WORK / 'chip.commit').read_text()}, the page at {commit()}. The fonts in it, Archivo and Martian Mono, "
            "are under the SIL Open Font License 1.1: playground/web/fonts. -->")
    (DIST / "index.html").write_text(html.replace("<html", f"{note}\n<html", 1))
    print(f"playground/dist/index.html, {len(html.encode()) // 1000} kB")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    args.add_argument("--page", action="store_true", help="build the page only")
    if not args.parse_args().page:
        chip()
    page()
