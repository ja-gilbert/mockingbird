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
    reg [7:0] m0, m1, m2, m3, m4, m5, m6, m7,
              m8, m9, m10, m11, m12, m13, m14, m15;
    reg [4:0] wp, rp;           // the extra bit tells full from empty

    assign empty = (wp == rp);
    assign full  = (wp[3:0] == rp[3:0]) && (wp[4] != rp[4]);
    assign rdata = (rp[3:0] == 4'd0) ? m0 :
                   (rp[3:0] == 4'd1) ? m1 :
                   (rp[3:0] == 4'd2) ? m2 :
                   (rp[3:0] == 4'd3) ? m3 :
                   (rp[3:0] == 4'd4) ? m4 :
                   (rp[3:0] == 4'd5) ? m5 :
                   (rp[3:0] == 4'd6) ? m6 :
                   (rp[3:0] == 4'd7) ? m7 :
                   (rp[3:0] == 4'd8) ? m8 :
                   (rp[3:0] == 4'd9) ? m9 :
                   (rp[3:0] == 4'd10) ? m10 :
                   (rp[3:0] == 4'd11) ? m11 :
                   (rp[3:0] == 4'd12) ? m12 :
                   (rp[3:0] == 4'd13) ? m13 :
                   (rp[3:0] == 4'd14) ? m14 : m15;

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
        if (push && !full) begin
            case (wp[3:0])
                4'd0: m0 <= wdata;
                4'd1: m1 <= wdata;
                4'd2: m2 <= wdata;
                4'd3: m3 <= wdata;
                4'd4: m4 <= wdata;
                4'd5: m5 <= wdata;
                4'd6: m6 <= wdata;
                4'd7: m7 <= wdata;
                4'd8: m8 <= wdata;
                4'd9: m9 <= wdata;
                4'd10: m10 <= wdata;
                4'd11: m11 <= wdata;
                4'd12: m12 <= wdata;
                4'd13: m13 <= wdata;
                4'd14: m14 <= wdata;
                4'd15: m15 <= wdata;
            endcase
        end
    end
endmodule
