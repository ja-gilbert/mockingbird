# Hazard3's JTAG debug transport module

The five Verilog files here are from Hazard3 by Luke Wren,
https://github.com/Wren6991/Hazard3, commit
8af992930f71a69b0e06c38734c1094f41a05ca0 of 2026-03-12, the head of its
default branch `stable` on 2026-12-22: `hdl/debug/dtm/hazard3_jtag_dtm.v`,
`hdl/debug/dtm/hazard3_jtag_dtm_core.v`,
`hdl/debug/cdc/hazard3_apb_async_bridge.v`,
`hdl/debug/cdc/hazard3_sync_1bit.v` and `hdl/debug/cdc/hazard3_reset_sync.v`.
Nobody in this project wrote them. Hazard3 is under the Apache License 2.0,
as this repository is: `LICENSE` is its licence file, unchanged.

They are the device in `test/tb_jtag.v`, where `test/test_jtag_hazard3.py`
runs `programs/jtag.s` against them (`make UNIT=jtag` in `test/`). They are
not part of the chip.

The files are as published, byte for byte. Icarus Verilog 12 elaborates them
beside the chip with no warning.

`hazard3_jtag_dtm` is the test access port of a RISC-V debug transport: the
sixteen states of IEEE 1149.1, an instruction register of 5 bits, and the
data registers IDCODE (instruction 0x01, and the one after a reset), DTMCS
(0x10), DMI (0x11, 41 bits) and BYPASS (every other instruction). It changes
TDO at the falling edge of TCK. Behind it is a bus port for a debug module,
where the bench puts sixteen plain registers. The module itself needs the
first four files. `hazard3_reset_sync` is used by the bench, for the reset
of the bus side, as Hazard3's own example does.

In one place the module differs from IEEE 1149.1: in Capture-IR it loads the
instruction it holds, where the standard asks for a fixed pattern that ends
in 01. So an instruction scan returns the instruction before it. The test
expects what the module does and says so.
