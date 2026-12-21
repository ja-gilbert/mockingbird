`default_nettype none
`timescale 1ns / 1ps

/* This testbench just instantiates the module and makes some convenient wires
   that can be driven / tested by the cocotb test.py.
*/
module tb ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
    #1;
  end

  // Wire up the inputs and outputs:
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  // uo_out[0] as a one-bit net. cocotb's FallingEdge takes a one-bit signal only,
  // and cocotbext-uart's UartSink in test_uart_cocotbext.py waits for one there.
  wire uo_out0 = uo_out[0];

  // uo_out[2] and uo_out[3] as one-bit nets: CS and SCK of the SPI master programs. The device models
  // of cocotbext-spi in test_spi_master_cocotbext.py wait for edges on both.
  wire uo_out2 = uo_out[2];
  wire uo_out3 = uo_out[3];

  // The I2C bus of programs/i2c_target.s as the outside controller of test_i2c_target_outside.py sees it.
  // That test resolves the open-drain lines every clock and writes them here: cocotbext-i2c waits for
  // edges of SCL, and cocotb's triggers take a one-bit signal only.
  reg i2c_sda = 1'b1;
  reg i2c_scl = 1'b1;

  // Replace tt_um_example with your module name:
  tt_um_ja_gilbert_mockingbird user_project (
      .ui_in  (ui_in),    // Dedicated inputs
      .uo_out (uo_out),   // Dedicated outputs
      .uio_in (uio_in),   // IOs: Input path
      .uio_out(uio_out),  // IOs: Output path
      .uio_oe (uio_oe),   // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),      // enable - goes high when design is selected
      .clk    (clk),      // clock
      .rst_n  (rst_n)     // not reset
  );

endmodule
