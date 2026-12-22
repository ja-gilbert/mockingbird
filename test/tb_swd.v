`default_nettype none
`timescale 1ns / 1ps

/* Bench top for test_swd_opendap.py: the chip and OpenDAP's serial-wire debug
   port on two wires. OpenDAP is in test/opendap/ and was not written here: see
   the README.md there. SWCLK is uo_out[6]. SWDIO is pad 12, uio[4]: one net
   with a pull-up that both sides drive push-pull, so two drivers with
   different levels show as X. test/tb.v stays as it is, because it is also
   the gate-level bench.
*/
module tb_swd ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    $dumpfile("tb_swd.fst");
    $dumpvars(0, tb_swd);
    #1;
  end

  // Wire up the inputs and outputs:
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;   // bits 7..5 and 3..0 go to the chip; bit 4 comes from the SWDIO net below
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  // The two wires. An enabled pad drives its level, a pad that is not enabled
  // lets go.
  wire swclk = uo_out[6];
  tri1 swdio;
  wire chip_drives = uio_oe[4];
  assign swdio = chip_drives ? uio_out[4] : 1'bz;

  tt_um_ja_gilbert_mockingbird user_project (
      .ui_in  (ui_in),                              // Dedicated inputs
      .uo_out (uo_out),                             // Dedicated outputs
      .uio_in ({uio_in[7:5], swdio, uio_in[3:0]}),  // IOs: Input path
      .uio_out(uio_out),                            // IOs: Output path
      .uio_oe (uio_oe),                             // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),                                // enable - goes high when design is selected
      .clk    (clk),                                // clock
      .rst_n  (rst_n)                               // not reset
  );

  // The debug port's side of SWDIO. OpenDAP changes its output and its enable
  // at the rising edge of SWCLK with no delay. dp_delay, in ns, is the
  // clock-to-output time the test gives it: both reach the net that much later.
  reg dp_rst_n = 1'b0;      // the test holds the debug port in reset until the chip's outputs are known
  integer dp_delay = 0;
  wire dp_swdo;
  wire dp_swdo_en;
  reg dp_swdo_d = 1'b0;
  reg dp_swdo_en_d = 1'b0;
  always @(dp_swdo) dp_swdo_d <= #(dp_delay) dp_swdo;
  always @(dp_swdo_en) dp_swdo_en_d <= #(dp_delay) dp_swdo_en;
  assign swdio = dp_swdo_en_d ? dp_swdo_d : 1'bz;

  // A stand-in for an access port: 64 registers clocked by SWCLK. A read puts
  // its register in ap_rdata one clock later, and the debug port sends what
  // ap_rdata held before. So reads are posted, as the standard has them: each
  // returns the result of the read before it, and RDBUFF returns the last.
  // The test takes ap_rdy low to make the debug port answer WAIT.
  wire [7:0] ap_sel;
  wire [5:0] ap_addr;
  wire [31:0] ap_wdata;
  wire ap_wen;
  wire ap_ren;
  wire ap_abort;
  reg [31:0] ap_rdata;
  reg ap_rdy = 1'b1;
  reg [31:0] ap_regs[0:63];
  integer k;
  always @(posedge swclk or negedge dp_rst_n) begin
    if (!dp_rst_n) begin
      ap_rdata <= 32'h0;
      for (k = 0; k < 64; k = k + 1) ap_regs[k] <= 32'h0;
    end else begin
      if (ap_wen) ap_regs[ap_addr] <= ap_wdata;
      if (ap_ren) ap_rdata <= ap_regs[ap_addr];
    end
  end

  // The power-up and reset acknowledges follow their requests at once, so
  // CTRL/STAT reads 0xF0000000 after 0x50000000 is written. DPIDR is the one of
  // the brief's session.
  wire cdbgpwrupreq;
  wire csyspwrupreq;
  wire cdbgrstreq;

  opendap_sw_dp #(
      .DPIDR(32'h4C013477)
  ) dp (
      .swclk       (swclk),
      .rst_n       (dp_rst_n),
      .swdi        (swdio),
      .swdo        (dp_swdo),
      .swdo_en     (dp_swdo_en),
      .cdbgpwrupreq(cdbgpwrupreq),
      .cdbgpwrupack(cdbgpwrupreq),
      .csyspwrupreq(csyspwrupreq),
      .csyspwrupack(csyspwrupreq),
      .cdbgrstreq  (cdbgrstreq),
      .cdbgrstack  (cdbgrstreq),
      .instid      (4'h0),
      .eventstat   (1'b0),
      .ap_sel      (ap_sel),
      .ap_addr     (ap_addr),
      .ap_wdata    (ap_wdata),
      .ap_wen      (ap_wen),
      .ap_ren      (ap_ren),
      .ap_abort    (ap_abort),
      .ap_rdata    (ap_rdata),
      .ap_rdy      (ap_rdy),
      .ap_err      (1'b0)
  );

  // What the test reads each clock, as one vector: OpenDAP's link state (0
  // dormant, 1 reset, 2 active, 3 locked out), SWDIO is neither 0 nor 1, both
  // sides drive, the debug port drives, the chip drives, SWDIO, SWCLK.
  wire [7:0] watch = {
    dp.serial_comms.link_state, swdio !== 1'b0 && swdio !== 1'b1, chip_drives & dp_swdo_en_d, dp_swdo_en_d, chip_drives, swdio === 1'b1, swclk
  };

endmodule
