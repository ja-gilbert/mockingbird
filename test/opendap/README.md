# OpenDAP's serial-wire debug port

The four Verilog files here are from OpenDAP by Luke Wren,
https://github.com/Wren6991/OpenDAP, commit
0fdf995be06c9f26379d811d08d0cbc104f34c03 of 2023-03-18: `hdl/opendap_sw_dp.v`,
`hdl/opendap_sw_dp_serial_comms.v`, `hdl/opendap_swd_dormant_monitor.v` and
`hdl/cells/opendap_swdio_registers.v`. Nobody in this project wrote them.
OpenDAP is under CC0 1.0: `LICENSE` is its licence file, unchanged. Its
readme calls it early work in progress.

They are the device in `test/tb_swd.v`, where `test/test_swd_opendap.py` runs
`programs/swd.s` against them (`make UNIT=swd` in `test/`). They are not part
of the chip.

The files are as published, apart from eight lines. Icarus Verilog 12 does
not elaborate the published files ("Unable to assign to unresolved wires"):
`swdo` and `swdo_en` are declared `output reg`, assigned in an always block
and also driven by the instance of `opendap_swdio_flops`. That instance
already registers `swdo_nxt` and `swdo_en_nxt`, so the two outputs become
wires and the four assignments go:

```diff
--- a/hdl/opendap_sw_dp.v
+++ b/opendap_sw_dp.v
@@ -17,8 +17,8 @@
 	input  wire        rst_n,
 
 	input  wire        swdi,
-	output reg         swdo,
-	output reg         swdo_en,
+	output wire        swdo,
+	output wire        swdo_en,
 
 	output wire        cdbgpwrupreq,
 	input  wire        cdbgpwrupack,
--- a/hdl/opendap_sw_dp_serial_comms.v
+++ b/opendap_sw_dp_serial_comms.v
@@ -14,8 +14,8 @@
 	input  wire        rst_n,
 
 	input  wire        swdi,
-	output reg         swdo,
-	output reg         swdo_en,
+	output wire        swdo,
+	output wire        swdo_en,
 
 	output wire [1:0]  bus_addr,
 	output wire        bus_r_nw,
@@ -355,15 +355,11 @@
 		phase       <= PHASE_IDLE;
 		bit_ctr     <= 6'h0;
 		data_parity <= 1'b0;
-		swdo        <= 1'b0;
-		swdo_en     <= 1'b0;
 	end else begin
 		link_state  <= link_state_nxt;
 		phase       <= phase_nxt;
 		bit_ctr     <= bit_ctr_nxt;
 		data_parity <= data_parity_nxt;
-		swdo        <= swdo_nxt;
-		swdo_en     <= swdo_en_nxt;
 	end
 end
 
```
