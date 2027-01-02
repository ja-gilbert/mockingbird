`default_nettype none
`timescale 1ns / 1ps

/* Bench top for test_arty_memory.py: the board of tb_arty.v, with a watch on
   every memory block of the chip. Written by Claude; see docs/ai-use.md. The
   memory that is watched is Jamie's, in fpga/, from docs/arty-memory-brief.md.

   A watch hangs on the pins of one block as the chip drives them, and holds
   IHP's own model of the block beside it (test/sram_model), on the same pins.
   The reference is therefore never the memory under test and nothing that was
   written for this bench.
*/
module memory_watch #(
    parameter AW = 8
) (
    input wire          clk,
    input wire          men,
    input wire          wen,
    input wire          ren,
    input wire [AW-1:0] addr,
    input wire [15:0]   din,
    input wire [15:0]   bm,
    input wire [15:0]   dout        // of the memory under test
);
  wire [15:0] right;                // of IHP's model
  SRAM_1P_behavioral_bm_bist #(
      .P_DATA_WIDTH(16),
      .P_ADDR_WIDTH(AW)
  ) ihp (
      .A_CLK(clk), .A_MEN(men), .A_WEN(wen), .A_REN(ren), .A_ADDR(addr), .A_DIN(din), .A_BM(bm),
      .A_DLY(1'b1), .A_DOUT(right),
      .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR({AW{1'b0}}), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0)
  );

  // The chip looks at the output in the clock after a read and in no other, so only those clocks count.
  // A bit that IHP's model does not know was never written: it may be anything.
  reg          read = 1'b0;
  reg [AW-1:0] at;
  always @(posedge clk) begin
    read <= men && ren && !wen;
    at   <= addr;
  end
  wire [15:0] known = ~(right ^ right);             // 1 or x
  wire [15:0] differs = dout ^ right;
  reg         wrong;
  integer     i;
  always @(*) begin
    wrong = 1'b0;
    for (i = 0; i < 16; i = i + 1)
      if (known[i] === 1'b1 && differs[i] !== 1'b0) wrong = 1'b1;
  end

  // Since the test last set clear: reads, those of a word that was written, wrong ones, the first wrong one; and in
  // how many clocks the output was a new word, or had an x in it.
  reg          clear = 1'b0;
  integer      reads = 0, checked = 0, faults = 0, clocks = 0, news = 0, unknown = 0;
  reg [15:0]   last;
  reg [AW-1:0] bad_at;
  reg [15:0]   bad_got, bad_want;
  time         bad_time;
  always @(negedge clk) begin
    last <= dout;
    if (clear) begin
      reads <= 0; checked <= 0; faults <= 0; clocks <= 0; news <= 0; unknown <= 0;
    end else begin
      clocks <= clocks + 1;
      if (dout !== last) news <= news + 1;
      if (^dout === 1'bx) unknown <= unknown + 1;
      if (read) begin
        reads <= reads + 1;
        if (^right !== 1'bx) checked <= checked + 1;
        if (wrong) begin
          faults <= faults + 1;
          if (faults == 0) begin
            bad_at <= at; bad_got <= dout; bad_want <= right; bad_time <= $time;
          end
        end
      end
    end
  end
endmodule

module tb_arty_memory ();
  tb_arty board ();

`ifdef HAVE_ARTY_TOP
  genvar e;
  generate
    for (e = 0; e < 4; e = e + 1) begin : engine
      memory_watch #(.AW(8)) watch (
          .clk (board.dut.chip.g[e].sram.A_CLK),
          .men (board.dut.chip.g[e].sram.A_MEN),
          .wen (board.dut.chip.g[e].sram.A_WEN),
          .ren (board.dut.chip.g[e].sram.A_REN),
          .addr(board.dut.chip.g[e].sram.A_ADDR),
          .din (board.dut.chip.g[e].sram.A_DIN),
          .bm  (board.dut.chip.g[e].sram.A_BM),
          .dout(board.dut.chip.g[e].sram.A_DOUT)
      );
    end
  endgenerate
`ifdef HAVE_FRAME_MEMORY
  memory_watch #(.AW(12)) frame (
      .clk (board.dut.chip.fmem.A_CLK),
      .men (board.dut.chip.fmem.A_MEN),
      .wen (board.dut.chip.fmem.A_WEN),
      .ren (board.dut.chip.fmem.A_REN),
      .addr(board.dut.chip.fmem.A_ADDR),
      .din (board.dut.chip.fmem.A_DIN),
      .bm  (board.dut.chip.fmem.A_BM),
      .dout(board.dut.chip.fmem.A_DOUT)
  );
`endif
`endif
endmodule
