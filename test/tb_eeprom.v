`default_nettype none
`timescale 1ns / 1ps

/* Bench top for test_i2c_eeprom.py: the chip with SDA (pad 8, uio[0]) and SCL
   (pad 9, uio[1]) on two pulled-up nets and, when the build has it, Microchip's
   Verilog model of the 24LC256 on the same nets. That file is not in the
   repository: see the docstring of test_i2c_eeprom.py. test/tb.v stays as it
   is, because it is also the gate-level bench.
*/
module tb_eeprom ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    $dumpfile("tb_eeprom.fst");
    $dumpvars(0, tb_eeprom);
    #1;
  end

  // Wire up the inputs and outputs:
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;   // bits 7..2 go to the chip; bits 1 and 0 come from the bus below
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  // The I2C bus: two nets, each with a pull-up.
  tri1 sda;
  tri1 scl;

  // The two pads as pads: an enabled pad drives its level, a pad that is not
  // enabled lets go. A program that drives a line high against the device
  // shows as X on the net.
  assign sda = uio_oe[0] ? uio_out[0] : 1'bz;
  assign scl = uio_oe[1] ? uio_out[1] : 1'bz;

  // The chip is pulling that line low. A line that is low while its wire here
  // is 0 is held by the device.
  wire sda_low = uio_oe[0] & ~uio_out[0];
  wire scl_low = uio_oe[1] & ~uio_out[1];

  tt_um_ja_gilbert_mockingbird user_project (
      .ui_in  (ui_in),                     // Dedicated inputs
      .uo_out (uo_out),                    // Dedicated outputs
      .uio_in ({uio_in[7:2], scl, sda}),   // IOs: Input path
      .uio_out(uio_out),                   // IOs: Output path
      .uio_oe (uio_oe),                    // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),                       // enable - goes high when design is selected
      .clk    (clk),                       // clock
      .rst_n  (rst_n)                      // not reset
  );

`ifdef HAVE_24LC256
  // Address pins low: the device answers 0xA0 and 0xA1. WP low: writes are
  // allowed. RESET low: it is no reset, it only enables the timing checks.
  M24LC256 eeprom (
      .A0   (1'b0),
      .A1   (1'b0),
      .A2   (1'b0),
      .WP   (1'b0),
      .SDA  (sda),
      .SCL  (scl),
      .RESET(1'b0)
  );

  // The memory array of the EEPROM model starts as X. The bench fills it with
  // 0xFF, which is what an erased part reads.
  integer k;
  initial begin
    for (k = 0; k < 32768; k = k + 1) eeprom.MemoryBlock[k] = 8'hFF;
  end
`endif

endmodule
