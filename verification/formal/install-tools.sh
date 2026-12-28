#!/bin/sh
# Installs what the proofs need on Ubuntu 24.04 (also WSL2): Yosys 0.33 from
# the Ubuntu package, SymbiYosys at the tag that matches it, and the Yices
# 2.6.5 solver built from source. About three minutes. CI runs this script
# (.github/workflows/formal.yaml). Written by Claude (docs/ai-use.md).
set -eu
sudo apt-get update
sudo apt-get install -y yosys gperf libgmp-dev autoconf build-essential curl python3-click
tmp=$(mktemp -d)
cd "$tmp"
curl -fsSL -o sby.tar.gz https://codeload.github.com/YosysHQ/sby/tar.gz/refs/tags/yosys-0.33
mkdir sby && tar xzf sby.tar.gz -C sby --strip-components=1
sudo make -C sby install
curl -fsSL -o yices.tar.gz https://codeload.github.com/SRI-CSL/yices2/tar.gz/refs/tags/Yices-2.6.5
mkdir yices && tar xzf yices.tar.gz -C yices --strip-components=1
(cd yices && autoconf && ./configure && make -j"$(nproc)" && sudo make install)
yosys -V
yices --version | head -1
sby --help > /dev/null && echo "sby runs"
