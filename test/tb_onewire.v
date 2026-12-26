`default_nettype none
`timescale 1ns / 1ps

/* Bench top for test_onewire_sockit.py: the chip and the 1-Wire slave model
   of sockit_owm on one wire. The model is in test/sockit_owm/ and was not
   written here: see the README.md there. The wire is pad 13, uio[5]: one net
   with a pull-up. The pad drives it the way a pad does, low or high when it
   is enabled, so a pad that drives high against a device that pulls shows as
   X. The net rises at once when the last one lets go. test/tb.v stays as it
   is, because it is also the gate-level bench.
*/
module tb_onewire ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    $dumpfile("tb_onewire.fst");
    $dumpvars(0, tb_onewire);
    #1;
  end

  // Wire up the inputs and outputs:
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;   // bits 7..6 and 4..0 go to the chip; bit 5 comes from the wire below
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  // The wire.
  tri1 owr;
  assign owr = uio_oe[5] ? uio_out[5] : 1'bz;

  tt_um_ja_gilbert_mockingbird user_project (
      .ui_in  (ui_in),                            // Dedicated inputs
      .uo_out (uo_out),                           // Dedicated outputs
      .uio_in ({uio_in[7:6], owr, uio_in[4:0]}),  // IOs: Input path
      .uio_out(uio_out),                          // IOs: Output path
      .uio_oe (uio_oe),                           // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),                              // enable - goes high when design is selected
      .clk    (clk),                              // clock
      .rst_n  (rst_n)                             // not reset
  );

  // Five devices, of which the test enables one at a time, or none. TS is the
  // model's one time in us, and with ovd high every time is TS / 8. At
  // standard speed TS = 15, 30 and 60 are a device at the early end, in the
  // middle and at the late end of the data sheets' windows. In overdrive the
  // same three are TS = 16, 30 and 48: 2, 3.75 and 6 us.
  // dat_r is the bit the enabled device sends in the next slot: with 0 it
  // pulls low for TS from the falling edge. dat_w is the level it found on
  // the wire TS after the last falling edge. A device that is not enabled
  // leaves dat_w alone.
  reg [4:0] dev_ena = 5'b00000;
  reg ovd = 1'b0;
  reg dat_r = 1'b1;
  wire dat_w;
  onewire_slave_model #(.TS(15.0)) dev15 (.ena(dev_ena[0]), .ovd(ovd), .dat_r(dat_r), .dat_w(dat_w), .owr(owr));
  onewire_slave_model #(.TS(30.0)) dev30 (.ena(dev_ena[1]), .ovd(ovd), .dat_r(dat_r), .dat_w(dat_w), .owr(owr));
  onewire_slave_model #(.TS(60.0)) dev60 (.ena(dev_ena[2]), .ovd(ovd), .dat_r(dat_r), .dat_w(dat_w), .owr(owr));
  onewire_slave_model #(.TS(16.0)) dev16 (.ena(dev_ena[3]), .ovd(ovd), .dat_r(dat_r), .dat_w(dat_w), .owr(owr));
  onewire_slave_model #(.TS(48.0)) dev48 (.ena(dev_ena[4]), .ovd(ovd), .dat_r(dat_r), .dat_w(dat_w), .owr(owr));

  // The chip pulls the wire low. One bit, because cocotb's edge triggers take
  // nothing wider.
  wire chip_pulls = uio_oe[5] & ~uio_out[5];

  // What the test reads each clock, as one vector: the wire is neither 0 nor
  // 1, the pad drives high, the wire is high, the chip pulls.
  wire [3:0] watch = {owr !== 1'b0 && owr !== 1'b1, uio_oe[5] & uio_out[5], owr === 1'b1, chip_pulls};

endmodule
