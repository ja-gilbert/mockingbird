`default_nettype none
// The memory macro for the chip proof: a box with the pins of
// RM_IHPSG13_1P_256x16_c2_bm_bist (src/sram_bb.v) whose output is any value
// in every clock.  Written by Claude (docs/ai-use.md).
//
// So what chip.sby proves holds whatever the macro puts out: a word that was
// never written, the undefined output after a write, a macro that does not
// work at all.  What the chip does at the macro's pins is stated in
// props/chip_props.vh (M1 to M7).  That the word an engine executes is the
// word the host loaded is shown in verification/model, with IHP's own model
// of the macro.
module RM_IHPSG13_1P_256x16_c2_bm_bist (
    input  wire        A_CLK,
    input  wire        A_MEN,
    input  wire        A_WEN,
    input  wire        A_REN,
    input  wire [7:0]  A_ADDR,
    input  wire [15:0] A_DIN,
    input  wire        A_DLY,
    output wire [15:0] A_DOUT,
    input  wire [15:0] A_BM,
    input  wire        A_BIST_CLK,
    input  wire        A_BIST_EN,
    input  wire        A_BIST_MEN,
    input  wire        A_BIST_WEN,
    input  wire        A_BIST_REN,
    input  wire [7:0]  A_BIST_ADDR,
    input  wire [15:0] A_BIST_DIN,
    input  wire [15:0] A_BIST_BM
);
    (* anyseq *) wire [15:0] any_word;
    assign A_DOUT = any_word;
endmodule
