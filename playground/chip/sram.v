`default_nettype none
`timescale 1ns / 1ps

// The program memory macro for the chip that runs in the browser. Written by
// Claude; see docs/ai-use.md.
//
// IHP's behavioural model (test/sram_model) does the work. Around it is one
// switch the playground can set from outside: while `dead` is 1 every read
// gives a new noise word, whatever is stored, as in test/dead_macro. The chip
// itself, src/, is compiled as it is.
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
    reg         dead = 1'b0;             // set from playground/chip/harness.cc
    reg         gone = 1'b0;             // the same, a clock later
    reg  [31:0] noise;                   // xorshift; what it starts from is up to the simulator
    wire [15:0] word;
    wire [31:0] n0 = noise + 32'd1;
    wire [31:0] n1 = n0 ^ (n0 << 13);
    wire [31:0] n2 = n1 ^ (n1 >> 17);

    always @(posedge A_CLK)
        gone <= dead;
    always @(posedge A_CLK)
        if (gone) noise <= n2 ^ (n2 << 5);

    SRAM_1P_behavioral_bm_bist #(.P_DATA_WIDTH(16), .P_ADDR_WIDTH(8)) core (
        .A_CLK(A_CLK), .A_MEN(A_MEN), .A_WEN(A_WEN), .A_REN(A_REN), .A_ADDR(A_ADDR), .A_DIN(A_DIN),
        .A_DLY(A_DLY), .A_DOUT(word), .A_BM(A_BM),
        .A_BIST_CLK(A_BIST_CLK), .A_BIST_EN(A_BIST_EN), .A_BIST_MEN(A_BIST_MEN), .A_BIST_WEN(A_BIST_WEN),
        .A_BIST_REN(A_BIST_REN), .A_BIST_ADDR(A_BIST_ADDR), .A_BIST_DIN(A_BIST_DIN), .A_BIST_BM(A_BIST_BM)
    );

    assign A_DOUT = gone ? noise[15:0] : word;
endmodule
