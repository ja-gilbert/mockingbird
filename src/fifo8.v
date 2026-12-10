`default_nettype none
// 16-deep, 8-bit, first-word-fall-through FIFO: rdata shows the head while
// !empty. Push into a full FIFO and pop from an empty one are ignored.
module fifo8 (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] wdata,
    input  wire       pop,
    output wire [7:0] rdata,
    output wire       empty,
    output wire       full
);
    reg [7:0] mem [0:15];       // sixteen bytes in an array, like the program memory in project.v
    reg [4:0] wp, rp;           // the extra bit tells full from empty

    assign empty = (wp == rp);
    assign full  = (wp[3:0] == rp[3:0]) && (wp[4] != rp[4]);
    assign rdata = mem[rp[3:0]];

    always @(posedge clk) begin
        if (!rst_n || flush) begin
            wp <= 5'd0;
            rp <= 5'd0;
        end else begin
            if (push && !full)
                wp <= wp + 5'd1;
            if (pop && !empty)
                rp <= rp + 5'd1;
        end
    end

    always @(posedge clk) begin
        if (push && !full)
            mem[wp[3:0]] <= wdata;
    end
endmodule
