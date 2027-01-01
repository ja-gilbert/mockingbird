`default_nettype none
`timescale 1ns / 1ps

/* Bench top for test_arty.py: the Arty A7 board around fpga/arty_top.v, with
   the real chip inside the wrapper. Written by Claude Code; see docs/ai-use.md.
   The wrapper is Jamie's, from docs/arty-brief.md, and the ports here are the
   ports of the brief's pin table, connected by name.

   test/Makefile (UNIT=arty) defines HAVE_ARTY_TOP when fpga/arty_top.v holds a
   module. Without it the bench is built with no wrapper and test_arty.py skips
   every test.

   The test drives the 100 MHz clock and every input. A pin that the
   constraints file gives a pull-up (ja, jc, host_cs_n, host_rst_n, eth_mdio)
   is a tri1 net here, with a driver of the test's that is on while its _en bit
   is 1: NAME_drv is the level, NAME_en switches the driver on.
*/

// Stand-in for Xilinx's clock buffer, which Vivado knows without a declaration.
module BUFG (
    input  wire I,
    output wire O
);
  assign O = I;
endmodule

module tb_arty ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    $dumpfile("tb_arty.fst");
    $dumpvars(0, tb_arty);
    #1;
  end

  reg        CLK100MHZ = 1'b0;
  reg        ck_rst = 1'b1;          // the RESET button: 1 at rest, 0 while pressed
  reg  [3:0] sw = 4'b0000;
  reg  [3:0] btn = 4'b0000;          // the push buttons, for a wrapper that has the port: 1 while pressed
  wire [3:0] led;
  reg        uart_txd_in = 1'b1;     // serial, from the PC
  wire       uart_rxd_out;           // serial, to the PC
  reg        host_mosi = 1'b0;
  wire       host_miso;
  reg        host_sck = 1'b0;
  wire [6:0] jd;
  wire       qspi_cs;
  wire       qspi_sck;
  wire       qspi_mosi;
  reg        qspi_miso = 1'b1;
  wire       qspi_wp_n;
  wire       qspi_hold_n;
  wire       eth_mdc;
  wire       eth_rstn;
  wire       eth_ref_clk;

  // The pins with a pull-up, and the test's driver on each.
  tri1 [7:0] ja;
  tri1 [4:0] jc;
  tri1       host_cs_n;
  tri1       host_rst_n;
  tri1       eth_mdio;

  reg  [7:0] ja_drv = 8'h00;
  reg  [7:0] ja_en = 8'h00;
  reg  [4:0] jc_drv = 5'h00;
  reg  [4:0] jc_en = 5'h00;
  reg        host_cs_n_drv = 1'b1;
  reg        host_cs_n_en = 1'b0;
  reg        host_rst_n_drv = 1'b1;
  reg        host_rst_n_en = 1'b0;
  reg        eth_mdio_drv = 1'b1;
  reg        eth_mdio_en = 1'b0;

  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : ja_driver
      assign ja[i] = ja_en[i] ? ja_drv[i] : 1'bz;
    end
    for (i = 0; i < 5; i = i + 1) begin : jc_driver
      assign jc[i] = jc_en[i] ? jc_drv[i] : 1'bz;
    end
  endgenerate
  assign host_cs_n  = host_cs_n_en ? host_cs_n_drv : 1'bz;
  assign host_rst_n = host_rst_n_en ? host_rst_n_drv : 1'bz;
  assign eth_mdio   = eth_mdio_en ? eth_mdio_drv : 1'bz;

`ifdef HAVE_ARTY_TOP
  arty_top dut (
      .CLK100MHZ   (CLK100MHZ),
      .ck_rst      (ck_rst),
      .sw          (sw),
`ifdef HAVE_ARTY_BTN
      .btn         (btn),
`endif
      .led         (led),
      .uart_txd_in (uart_txd_in),
      .uart_rxd_out(uart_rxd_out),
      .ja          (ja),
      .host_cs_n   (host_cs_n),
      .host_mosi   (host_mosi),
      .host_miso   (host_miso),
      .host_sck    (host_sck),
      .host_rst_n  (host_rst_n),
      .jc          (jc),
      .jd          (jd),
      .qspi_cs     (qspi_cs),
      .qspi_sck    (qspi_sck),
      .qspi_mosi   (qspi_mosi),
      .qspi_miso   (qspi_miso),
      .qspi_wp_n   (qspi_wp_n),
      .qspi_hold_n (qspi_hold_n),
      .eth_mdc     (eth_mdc),
      .eth_mdio    (eth_mdio),
      .eth_rstn    (eth_rstn),
      .eth_ref_clk (eth_ref_clk)
  );
`endif

endmodule
