`default_nettype none
`timescale 1ns / 1ps

/* Bench top for test_jtag_hazard3.py: the chip and the JTAG debug transport
   module of Hazard3 on four wires. The module is in test/hazard3/ and was not
   written here: see the README.md there. TCK is uo_out[2], TDI uo_out[3] and
   TMS uo_out[4], the pins of programs/jtag.s, and the module's TDO comes back
   on ui_in[0]. test/tb.v stays as it is, because it is also the gate-level
   bench.
*/
module tb_jtag ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    $dumpfile("tb_jtag.fst");
    $dumpvars(0, tb_jtag);
    #1;
  end

  // Wire up the inputs and outputs:
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;    // bits 7..1 go to the chip; bit 0 comes from the TDO wire below
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  wire tck = uo_out[2];
  wire tdi = uo_out[3];
  wire tms = uo_out[4];

  // The module changes TDO at the falling edge of TCK with no delay. tdo_delay,
  // in ns, is the clock-to-output time the test gives it: TDO reaches the wire
  // that much later. The wire has no start value, so a TDO that is X shows.
  integer tdo_delay = 0;
  wire dtm_tdo;
  reg tdo;
  always @(dtm_tdo) tdo <= #(tdo_delay) dtm_tdo;

  tt_um_ja_gilbert_mockingbird user_project (
      .ui_in  ({ui_in[7:1], tdo}),  // Dedicated inputs
      .uo_out (uo_out),             // Dedicated outputs
      .uio_in (uio_in),             // IOs: Input path
      .uio_out(uio_out),            // IOs: Output path
      .uio_oe (uio_oe),             // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),                // enable - goes high when design is selected
      .clk    (clk),                // clock
      .rst_n  (rst_n)               // not reset
  );

  // The test takes trst_n low and high again once the chip's outputs are known:
  // the module needs a falling edge on it to leave X.
  reg trst_n = 1'b1;

  // The bus side of the module runs on the chip's clock. Its reset comes from
  // the chip's reset through Hazard3's reset synchroniser, as in Hazard3's own
  // example.
  wire rst_n_dmi;
  hazard3_reset_sync dmi_reset (
      .clk      (clk),
      .rst_n_in (rst_n),
      .rst_n_out(rst_n_dmi)
  );

  // A stand-in for a debug module behind the module's APB port: sixteen 32-bit
  // registers at DMI addresses 0 to 15, always ready, never an error. It counts
  // the writes and the reads it takes.
  wire dmi_psel;
  wire dmi_penable;
  wire dmi_pwrite;
  wire [8:0] dmi_paddr;
  wire [31:0] dmi_pwdata;
  wire dmihardreset_req;
  reg [31:0] dm_regs[0:15];
  reg [7:0] dm_writes;
  reg [7:0] dm_reads;
  integer k;
  always @(posedge clk or negedge rst_n_dmi) begin
    if (!rst_n_dmi) begin
      dm_writes <= 8'd0;
      dm_reads  <= 8'd0;
      for (k = 0; k < 16; k = k + 1) dm_regs[k] <= 32'h0;
    end else if (dmi_psel && dmi_penable) begin
      if (dmi_pwrite) begin
        dm_regs[dmi_paddr[5:2]] <= dmi_pwdata;
        dm_writes <= dm_writes + 8'd1;
      end else begin
        dm_reads <= dm_reads + 8'd1;
      end
    end
  end

  hazard3_jtag_dtm #(
      .IDCODE(32'hDEADBEEF)
  ) dtm (
      .tck             (tck),
      .trst_n          (trst_n),
      .tms             (tms),
      .tdi             (tdi),
      .tdo             (dtm_tdo),
      .dmihardreset_req(dmihardreset_req),
      .clk_dmi         (clk),
      .rst_n_dmi       (rst_n_dmi),
      .dmi_psel        (dmi_psel),
      .dmi_penable     (dmi_penable),
      .dmi_pwrite      (dmi_pwrite),
      .dmi_paddr       (dmi_paddr),
      .dmi_pwdata      (dmi_pwdata),
      .dmi_prdata      (dm_regs[dmi_paddr[5:2]]),
      .dmi_pready      (1'b1),
      .dmi_pslverr     (1'b0)
  );

  // What the test reads each clock, as one vector: the module's TAP state (its
  // own numbering, 0 Test-Logic-Reset to 15 Update-IR), TDO on the wire is
  // neither 0 nor 1, TDO, TMS, TDI, TCK.
  wire [8:0] watch = {dtm.tap_state, tdo !== 1'b0 && tdo !== 1'b1, tdo === 1'b1, tms, tdi, tck};

endmodule
