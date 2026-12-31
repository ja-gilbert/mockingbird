// Says when an address leaves its array, for outside() in run_edits.py.
// Written by Claude; see docs/ai-use.md.
//
// `techmap` puts this around every array that memory_collect has found. The
// array itself stays, with the same ports, so an address or a write enable
// that was read from another array keeps its value. Fixed addresses are left
// out: `read_verilog -mem2reg` in the proofs treats those as Verilog does.
module \$mem_v2 (RD_CLK, RD_EN, RD_ARST, RD_SRST, RD_ADDR, RD_DATA, WR_CLK, WR_EN, WR_ADDR, WR_DATA);
    parameter MEMID = "";
    parameter signed SIZE = 4;
    parameter signed OFFSET = 0;
    parameter signed ABITS = 2;
    parameter signed WIDTH = 8;
    parameter INIT = 1'bx;
    parameter signed RD_PORTS = 1;
    parameter RD_CLK_ENABLE = 1'b1;
    parameter RD_CLK_POLARITY = 1'b1;
    parameter RD_TRANSPARENCY_MASK = 1'b0;
    parameter RD_COLLISION_X_MASK = 1'b0;
    parameter RD_WIDE_CONTINUATION = 1'b0;
    parameter RD_CE_OVER_SRST = 1'b0;
    parameter RD_ARST_VALUE = 1'b0;
    parameter RD_SRST_VALUE = 1'b0;
    parameter RD_INIT_VALUE = 1'b0;
    parameter signed WR_PORTS = 1;
    parameter WR_CLK_ENABLE = 1'b1;
    parameter WR_CLK_POLARITY = 1'b1;
    parameter WR_PRIORITY_MASK = 1'b0;
    parameter WR_WIDE_CONTINUATION = 1'b0;
    parameter [RD_PORTS*ABITS-1:0] _TECHMAP_CONSTMSK_RD_ADDR_ = 0;      // techmap says which address bits are fixed
    parameter [WR_PORTS*ABITS-1:0] _TECHMAP_CONSTMSK_WR_ADDR_ = 0;

    input  [RD_PORTS-1:0]       RD_CLK, RD_EN, RD_ARST, RD_SRST;
    input  [RD_PORTS*ABITS-1:0] RD_ADDR;
    output [RD_PORTS*WIDTH-1:0] RD_DATA;
    input  [WR_PORTS-1:0]       WR_CLK;
    input  [WR_PORTS*WIDTH-1:0] WR_EN, WR_DATA;
    input  [WR_PORTS*ABITS-1:0] WR_ADDR;

    genvar i;
    generate
        for (i = 0; i < RD_PORTS; i = i + 1) begin : rd
            wire [32:0] a = RD_ADDR[i*ABITS +: ABITS];
            if (!(&_TECHMAP_CONSTMSK_RD_ADDR_[i*ABITS +: ABITS]))
                \$assert inside (.A(a >= OFFSET && a < OFFSET + SIZE), .EN(1'b1));
        end
        for (i = 0; i < WR_PORTS; i = i + 1) begin : wr
            wire [32:0] a = WR_ADDR[i*ABITS +: ABITS];
            if (!(&_TECHMAP_CONSTMSK_WR_ADDR_[i*ABITS +: ABITS]))
                \$assert inside (.A(a >= OFFSET && a < OFFSET + SIZE), .EN(|WR_EN[i*WIDTH +: WIDTH]));
        end
    endgenerate

    \$mem_v2 #(
        .MEMID(MEMID), .SIZE(SIZE), .OFFSET(OFFSET), .ABITS(ABITS), .WIDTH(WIDTH), .INIT(INIT),
        .RD_PORTS(RD_PORTS), .RD_CLK_ENABLE(RD_CLK_ENABLE), .RD_CLK_POLARITY(RD_CLK_POLARITY),
        .RD_TRANSPARENCY_MASK(RD_TRANSPARENCY_MASK), .RD_COLLISION_X_MASK(RD_COLLISION_X_MASK),
        .RD_WIDE_CONTINUATION(RD_WIDE_CONTINUATION), .RD_CE_OVER_SRST(RD_CE_OVER_SRST),
        .RD_ARST_VALUE(RD_ARST_VALUE), .RD_SRST_VALUE(RD_SRST_VALUE), .RD_INIT_VALUE(RD_INIT_VALUE),
        .WR_PORTS(WR_PORTS), .WR_CLK_ENABLE(WR_CLK_ENABLE), .WR_CLK_POLARITY(WR_CLK_POLARITY),
        .WR_PRIORITY_MASK(WR_PRIORITY_MASK), .WR_WIDE_CONTINUATION(WR_WIDE_CONTINUATION)
    ) _TECHMAP_REPLACE_ (
        .RD_CLK(RD_CLK), .RD_EN(RD_EN), .RD_ARST(RD_ARST), .RD_SRST(RD_SRST), .RD_ADDR(RD_ADDR), .RD_DATA(RD_DATA),
        .WR_CLK(WR_CLK), .WR_EN(WR_EN), .WR_ADDR(WR_ADDR), .WR_DATA(WR_DATA)
    );
endmodule
