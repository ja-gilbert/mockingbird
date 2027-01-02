`default_nettype none
`timescale 1ns / 1ps

// The RTL beside the chip of the page. Written by Claude; see docs/ai-use.md.
//
// +log=FILE holds, for every clock from the reset on, six bytes: {0, rst_n,
// 0, 0, dead[3:0]}, uio_in and ui_in as they stood at the clock edge, then
// uio_oe, uio_out and uo_out of chip.wasm after it. The RTL in Icarus gets the
// same inputs, and every output bit has to be the same after every edge. A bit
// that is x here counts as different.
module rtl;
    reg        clk = 1'b0, rst_n;
    reg  [7:0] ui_in, uio_in;
    wire [7:0] uo_out, uio_out, uio_oe;
    reg [47:0] line;
    reg [1023:0] name;
    integer    log, clocks, wrong;

    tt_um_ja_gilbert_mockingbird chip (
        .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
        .ena(1'b1), .clk(clk), .rst_n(rst_n)
    );

`ifdef SWITCH
    // chip/sram.v in place of IHP's wrapper. Its noise starts from another number than in the page, so an output
    // that hangs on a word of noise shows up as a difference.
    genvar k;
    generate
        for (k = 0; k < 4; k = k + 1) begin : g
            initial chip.g[k].sram.noise = $random;
            always @(line) chip.g[k].sram.dead = line[40 + k];
        end
    endgenerate
`endif

`ifdef FRAME
    // A program may read words of the frame memory that nobody wrote: 0 here, and 0 in the page's chip with seed 0.
    integer i;
    initial for (i = 0; i < 4096; i = i + 1) chip.fmem.i_SRAM_1P_behavioral_bm_bist.memory[i] = 16'd0;
`endif

    initial begin
        if (!$value$plusargs("log=%s", name)) $finish;
        log = $fopen(name, "rb");
        clocks = 0;
        wrong = 0;
        while ($fread(line, log) == 6) begin
            {rst_n, uio_in, ui_in} = {line[46], line[39:24]};
            #10 clk = 1'b1;
            #5 if (rst_n && {uio_oe, uio_out, uo_out} !== line[23:0]) begin
                if (wrong < 5) $display("clock %0d: RTL %h %h %h, page %h %h %h", clocks, uio_oe, uio_out, uo_out,
                                        line[23:16], line[15:8], line[7:0]);
                wrong = wrong + 1;
            end
            #5 clk = 1'b0;
            clocks = clocks + 1;
        end
        $display("%0d clocks, %0d different", clocks, wrong);
        $finish;
    end
endmodule
