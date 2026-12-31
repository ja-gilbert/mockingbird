Behavioural models of the IHP memory macros RM_IHPSG13_1P_256x16_c2_bm_bist
(program memory) and RM_IHPSG13_1P_4096x16_c3_bm_bist (frame memory), for
simulation of the RTL and of the gate-level netlist. Not ours, and not
changed: the three Verilog files are IHP's (Apache-2.0, (c) IHP PDK
Authors), from IHP-Open-PDK, ihp-sg13g2/libs.ref/sg13g2_sram/verilog at
commit 89d42ee6, which ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram links to. The
first macro's file and the core they share were copied from Tiny Tapeout's
example project, test/sram_model of TinyTapeout/ttihp-cmos5l-sram-example at
commit 15ac9bc, byte for byte. The second macro's file was added on
2026-12-31 from IHP-Open-PDK at the same commit, byte for byte; it sets the
same core to 4,096 words.

test/Makefile adds them to every build that holds the chip, with FUNCTIONAL
and SIM defined: SIM leaves out the empty declaration of the macro in
src/sram_bb.v, which synthesis and the linter use.

What the model does, as far as the tests lean on it: one port; a read puts
the word on A_DOUT after the clock edge and it stays until the next read; a
write does not change A_DOUT unless A_REN is high with it; every word and
A_DOUT are x until written or read.

This note was written by Claude; see docs/ai-use.md.
