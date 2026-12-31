`default_nettype none
`timescale 1ns / 1ps

// Memory macros that do not work, in the place of IHP's models of
// RM_IHPSG13_1P_256x16_c2_bm_bist (the four program memories) and of
// RM_IHPSG13_1P_4096x16_c3_bm_bist (the frame memory): `make UNIT=deadmem`
// in test/, for test_dead_macro.py. Written by Claude; see docs/ai-use.md.
//
// Each stores nothing. After every clock edge A_DOUT is a new random word,
// whatever the pins ask for, or x in every clock once the test has set
// give_x. That is a functional picture of a dead memory and no more: a
// macro that fails electrically, loads the supply or disturbs its
// neighbours is not shown by any simulation.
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
    reg        give_x = 1'b0;       // set from the test bench
    reg [15:0] word;
    integer    seed = 1229;

    always @(posedge A_CLK)
        word <= $random(seed);

    assign A_DOUT = give_x ? 16'hxxxx : word;

    wire _unused = &{A_MEN, A_WEN, A_REN, A_ADDR, A_DIN, A_DLY, A_BM, A_BIST_CLK, A_BIST_EN, A_BIST_MEN,
                     A_BIST_WEN, A_BIST_REN, A_BIST_ADDR, A_BIST_DIN, A_BIST_BM, 1'b0};
endmodule

// The frame memory's macro: the same, with 12 address bits.
module RM_IHPSG13_1P_4096x16_c3_bm_bist (
    input  wire        A_CLK,
    input  wire        A_MEN,
    input  wire        A_WEN,
    input  wire        A_REN,
    input  wire [11:0] A_ADDR,
    input  wire [15:0] A_DIN,
    input  wire        A_DLY,
    output wire [15:0] A_DOUT,
    input  wire [15:0] A_BM,
    input  wire        A_BIST_CLK,
    input  wire        A_BIST_EN,
    input  wire        A_BIST_MEN,
    input  wire        A_BIST_WEN,
    input  wire        A_BIST_REN,
    input  wire [11:0] A_BIST_ADDR,
    input  wire [15:0] A_BIST_DIN,
    input  wire [15:0] A_BIST_BM
);
    reg        give_x = 1'b0;       // set from the test bench
    reg [15:0] word;
    integer    seed = 4099;

    always @(posedge A_CLK)
        word <= $random(seed);

    assign A_DOUT = give_x ? 16'hxxxx : word;

    wire _unused = &{A_MEN, A_WEN, A_REN, A_ADDR, A_DIN, A_DLY, A_BM, A_BIST_CLK, A_BIST_EN, A_BIST_MEN,
                     A_BIST_WEN, A_BIST_REN, A_BIST_ADDR, A_BIST_DIN, A_BIST_BM, 1'b0};
endmodule
