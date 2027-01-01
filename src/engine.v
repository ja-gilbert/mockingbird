module engine (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,        // one-clock pulse per engine tick (divider, mine)
    input  wire        clr,         // one-clock pulse: restart (host CTRL.CLR)
    input  wire [7:0]  start_pc,    // loaded into pc by clr
    input wire  [7:0]  last,        // last program address before sequential wrap
    input  wire        out_right,   // SHIFT bit 0
    input  wire        in_right,    // SHIFT bit 1
    input  wire [3:0]  jmppin,      // JMPPIN
    output reg  [7:0]  pc,          // address of the current instruction
    output wire [7:0]  fetch,       // address to read at upcoming clock edge
    input  wire [15:0] instr,       // word at pc: SRAM output or engine 0's fallback copy
    input  wire [15:0] in_pins,     // synchronized input space
    output wire [15:0] out_we,      // per-pin write strobes, only during an executing tick
    output wire [15:0] out_wdata,
    output wire [15:0] oe_we,       // bits 0..7 are ignored by the pin file
    output wire [15:0] oe_wdata,
    input  wire        tx_empty,    // TX FIFO, host -> engine
    input  wire [7:0]  tx_rdata,    // head, valid while !tx_empty
    output wire        tx_pop,      // pulse: FIFO drops its head at this edge
    input  wire        rx_full,     // RX FIFO, engine -> host
    output wire        rx_push,     // pulse: FIFO stores rx_wdata at this edge
    output wire [7:0]  rx_wdata,
    output wire        rx_drop,     // pulse: non-blocking PUSH hit a full FIFO
    input wire  [7:0]  ln_byte,     // received byte, valid while ln_waits
    input wire         ln_waits,    // a received byte is waiting
    input wire         ln_ended,    // end of packet waiting to be acknowledged
    input wire         ln_held,     // transmit holding register is occupied
    output wire        ln_take,     // pulse: consume the received byte
    output wire        ln_clear,    // pulse: acknowledge the end of packet
    output wire        ln_send,     // pulse: load the transmit holding register
    output wire [7:0]  ln_wdata,    // byte to send, from OSR
    input wire  [31:0] poly,        // CRC polynomial
    output reg         stalled      // status bit 3
);
    // ---- state (docs/isa-v0.md "Engine state", with the version 1 changes
    //      in docs/isa-v1.md)
    reg [7:0] x, y, isr, osr;
    reg [31:0] crc;
    reg [3:0] delay;
    reg [2:0] crc_bit; // next bit of the byte to process during CRCB

    // ---- decode (docs/isa-v0.md, "Instruction format")
    wire [3:0] op = instr[15:12];
    wire [3:0] dly = instr[11:8];
    wire [7:0] arg = instr[7:0];
    
    // ---- opcodes (docs/isa-v0.md, instruction table, and docs/isa-v1.md, "CRC register", "Far jump", and "Line unit"; same numbers as isa.py)
    localparam [3:0] JMP = 4'd0, WAIT = 4'd1, IN = 4'd2, OUT = 4'd3, PUSH = 4'd4,
                     PULL = 4'd5, MOV = 4'd6, SET = 4'd7, SETP = 4'd8, OP_CRC = 4'd9,
                     JMPF = 4'd10, RECV = 4'd11, SEND= 4'd12, CRCB = 4'd13;
    
    // ---- argument fields . Bit 7 means something different per opcode, 
    //      so it gets one name per meaning, they are all the same wire.
    //      CRC reads arg[7], arg[1:0], arg[1] and arg[0] directly, at crc_data and crc_next.
    //      CRCB reads arg[0] directly, at crcb_data and crcb_right.
    wire [2:0] cond = (op == JMPF) ? instr[11:9] : arg[7:5]; // JMP, JMPF 
    wire [4:0] target  = arg[4:0];     // JMP
    wire       pol     = arg[7];       // WAIT: level to wait for
    wire       limit   = arg[6];       // WAIT: 1 = limit wait using X
    wire       blk     = arg[7];       // PUSH, PULL: 1 = blocking
    wire       dir     = arg[7];       // OUT, SETP: 1 = write oe instead of out
    wire       in_null = arg[7];       // IN: 1 = shift in zeros
    wire       sreg    = arg[7];       // SET: 0 = X, 1 = Y
    wire [3:0] pidx    = arg[3:0];     // WAIT, SETP: pin index
    wire [3:0] gidx    = arg[6:3];     // IN, OUT: first pin of the group
    wire [3:0] n       = (arg[2:0] == 3'd0) ? 4'd8 : {1'b0, arg[2:0]};  // count, 0 means 8
    wire [2:0] dst     = arg[7:5];     // MOV
    wire [1:0] mop     = arg[4:3];     // MOV
    wire [2:0] src     = arg[2:0];     // MOV
    wire       mov_ok  = (dst <= 3'd3) && (src != 3'd5) && (mop != 2'd3);  // else NOP
    wire [6:0] imm     = arg[6:0];     // SET
    wire       sval    = arg[6];       // SETP: value to write

    // ---- stall: a function of the instruction, current inputs and X
    wire stall = (op == WAIT && in_pins[pidx] != pol && (!limit || x != 8'd0))
              || (op == PULL && blk && tx_empty)
              || (op == PUSH && blk && rx_full)
              || (op == RECV && !ln_waits && !ln_ended) // neither a byte nor an end is waiting
              || (op == SEND && ln_held);              // transmit holding register is occupied

    wire exec      = tick && (delay == 4'd0);               // this tick decodes instr
    wire crcb_more = (op == CRCB) && (crc_bit != 3'd7);     // CRCB has another bit after this one; hold PC and delay
    wire fire      = exec && !stall && !clr && !crcb_more;  // instruction completes at this edge

    
    // ---- OUT data: the n bits leaving OSR. odata bit k goes to pin gidx + k.
    wire [7:0]  omask = ~(8'hFF << n);                                    // low n bits set
    wire [7:0]  odata = out_right ? (osr & omask) : ((osr >> (4'd8 - n)) & omask);

    // ---- pin writes: OUT writes a group, SETP writes one pin; dir picks out vs oe.
    //      A bit shifted past 15 is dropped, which is the "indices beyond 15" rule.
    wire        pin_wr = fire && (op == OUT || op == SETP);
    wire [15:0] pin_we = (op == OUT) ? ({8'd0, omask} << gidx) : (16'd1 << pidx);
    wire [15:0] pin_wd = (op == OUT) ? ({8'd0, odata} << gidx) : ({15'd0, sval} << pidx);

    assign out_we    = (pin_wr && !dir) ? pin_we : 16'd0;
    assign oe_we     = (pin_wr &&  dir) ? pin_we : 16'd0;
    assign out_wdata = pin_wd;        // only read where a we bit is set
    assign oe_wdata  = pin_wd;

    // ---- FIFO strobes. A blocking PUSH on full or PULL on empty never fires
    //      (it stalls), so rx_drop can only come from a non-blocking PUSH.
    assign tx_pop   = fire && (op == PULL) && !tx_empty;
    assign rx_push  = fire && (op == PUSH) && !rx_full;
    assign rx_drop  = fire && (op == PUSH) &&  rx_full;
    assign rx_wdata = isr;

    // ---- Line unit strobes. A waiting byte takes priority over an end.
    assign ln_take  = fire && (op == RECV) && ln_waits;              // consume waiting byte
    assign ln_clear = fire && (op == RECV) && !ln_waits && ln_ended; // acknowledge the end after all bytes
    assign ln_send  = fire && (op == SEND);                          // load the holding register
    assign ln_wdata = osr;                                           // SEND leaves OSR unchanged  

    // ---- IN data: n pins starting at gidx, or zeros. idata bit k came from pin gidx + k.
    wire [15:0] in_sh = in_pins >> gidx;
    wire [7:0]  idata = in_null ? 8'd0 : (in_sh[7:0] & omask);

    // ---- next register values, one wire each. Pass 5 only picks which one to latch.
    wire [7:0]  isr_in  = in_right  ? ((isr >> n) | (idata << (4'd8 - n)))   // LSB first
                                    : ((isr << n) | idata);                  // MSB first
    wire [7:0]  osr_out = out_right ? (osr >> n) : (osr << n);               // sent bits leave
    wire [7:0]  osr_in  = tx_empty  ? x : tx_rdata;                          // PULL; empty => NOBLOCK

    // ---- CRCB: select the source byte and visit its bits in shift order.
    //      Neither shift register changes during the eight ticks.
    wire [7:0]  crcb_data  = arg[0] ? isr : osr;
    wire        crcb_right = arg[0] ? in_right : out_right;
    wire [2:0]  crcb_idx   = crcb_right ? crc_bit : ~crc_bit; 

    // ---- CRC: select the data bit for a single CRC step.
    wire crc_data = (op == CRCB)       ? crcb_data[crcb_idx]
                  : (arg[1:0] == 2'd0) ? (out_right ? osr[0] : osr[7])
                  : (arg[1:0] == 2'd1) ? (in_right ? isr[7] : isr[0])
                  : (arg[1:0] == 2'd2) ? in_pins[jmppin]
                  : crc[0];

    // ---- CRC step: shift right, XOR with poly when the data bit differs from crc[0].
    wire [31:0] crc_step = (crc >> 1) ^ ((crc[0] != crc_data) ? poly : 32'd0);

    // ---- CRC ONES: propagate the highest set bit of poly down to bit 0.
    wire [31:0] mask1 = poly | (poly >> 1);
    wire [31:0] mask2 = mask1 | (mask1 >> 2);
    wire [31:0] mask4 = mask2 | (mask2 >> 4);
    wire [31:0] mask8 = mask4 | (mask4 >> 8);
    wire [31:0] mask16 = mask8 | (mask8 >> 16);

    // ---- CRC: bit 7 selects a load (ZEROS, ONES or SWAP), otherwise one CRC step.
    // For loads, bit 1 selects SWAP, else bit 0 selects ONES or ZERO.
    wire [31:0] crc_next = !arg[7] ? crc_step 
                        : arg[1] ? {crc[15:0], crc[31:16]}
                        : arg[0] ? mask16 
                        : 32'd0;

    // ---- MOV: pick the source, then apply the op
    wire [7:0] msrc = (src == 3'd0) ? x
                    : (src == 3'd1) ? y
                    : (src == 3'd2) ? isr
                    : (src == 3'd3) ? osr
                    : (src == 3'd6) ? crc[7:0]
                    : (src == 3'd7) ? crc[15:8]
                    : 8'd0;                          // 4 = NULL, 5 = invalid
    wire [7:0]  mrev = {msrc[0], msrc[1], msrc[2], msrc[3], msrc[4], msrc[5], msrc[6], msrc[7]};
    wire [7:0]  mval = (mop == 2'd1) ? ~msrc : (mop == 2'd2) ? mrev : msrc;

    // ---- JMP and JMPF: the condition table, then the next pc for every instruction.
    wire        jpin  = in_pins[jmppin];
    wire        taken = (cond == 3'd0) ? 1'b1
                      : (cond == 3'd1) ? (x == 8'd0)
                      : (cond == 3'd2) ? (x != 8'd0)      // X--: pass 5 does the decrement
                      : (cond == 3'd3) ? (y == 8'd0)
                      : (cond == 3'd4) ? (y != 8'd0)      // Y--
                      : (cond == 3'd5) ? (x != y)
                      : (cond == 3'd6) ? jpin : !jpin;
    // Taken jumps override LAST; JMP stays within its current page.
    wire [7:0]  pc_next = (op == JMP && taken)  ? {pc[7:5], target} 
                        : (op == JMPF && taken) ? arg
                        : ln_clear              ? arg  // RECV at packet end jumps to full 8-bit target
                        : (pc == last)          ? 8'd0 
                        : pc + 8'd1;
                        
    // Fetch the instruction at the address PC will hold after this edge.
    assign fetch = !rst_n ? 8'd0 : clr ? start_pc : fire ? pc_next : pc;
    
    // ---- the one clocked block. Priority: reset, then clr, then a tick.
    always @(posedge clk) begin
        if (!rst_n) begin
            pc      <= 8'd0;
            x       <= 8'd0;
            y       <= 8'd0;
            isr     <= 8'd0;
            osr     <= 8'd0;
            crc     <= 32'd0;
            crc_bit <= 3'd0;
            delay   <= 4'd0;
            stalled <= 1'b0;

        end else if (clr) begin
            pc      <= start_pc;                // the only difference from reset
            x       <= 8'd0;
            y       <= 8'd0;
            isr     <= 8'd0;
            osr     <= 8'd0;
            crc     <= 32'd0;
            crc_bit <= 3'd0;
            delay   <= 4'd0;
            stalled <= 1'b0;
            
        end else if (tick) begin
            if (delay != 4'd0)
                delay <= delay - 4'd1;          // still paying for the last instruction

            else if (stall) begin
                stalled <= 1'b1;                // hold state except X during a limited WAIT
                if (op == WAIT && limit)
                    x <= x - 8'd1;

            end else if (crcb_more) begin
                // CRCB ticks 1 to 7: take one bit and hold PC and delay.
                // The engine is working, so STALLED stays low.
                crc     <= crc_step;
                crc_bit <= crc_bit + 3'd1;
                stalled <= 1'b0;

            end else begin
                stalled <= 1'b0;
                pc      <= pc_next;
                delay   <= (op == JMPF) ? 4'd0 : dly;
                crc_bit <= 3'd0; // every completed instruction resets the CRCB bit index

                case (op)
                    JMP, JMPF: if (taken && cond == 3'd2)      x <= x - 8'd1;
                               else if (taken && cond == 3'd4) y <= y - 8'd1;
                    IN:   isr <= isr_in;
                    OUT:  osr <= osr_out;
                    PUSH: isr <= 8'd0;          // pushed or dropped, ISR clears either way
                    PULL: osr <= osr_in;
                    MOV:  if (mov_ok)
                              case (dst)
                                  3'd0: x   <= mval;
                                  3'd1: y   <= mval;
                                  3'd2: isr <= mval;
                                  3'd3: osr <= mval;
                                  default: ;    // unreachable: mov_ok means dst <= 3
                              endcase

                    SET:  if (sreg) y <= {1'b0, imm};
                          else      x <= {1'b0, imm};
                    OP_CRC: crc <= crc_next;
                    CRCB:   crc <= crc_step;           // eighth bit completes CRCB and starts its delay
                    RECV: if (ln_take) isr <= ln_byte; // RECV takes a whole byte. An end leaves ISR unchanged.
                    default: ;                         // WAIT, SETP, SEND and opcodes 14 and 15 make no register changes.
                endcase
            end
        end
    end

    // in_sh is 16 bits wide only so the shift is; IN never reads past 8 pins
    wire _unused = &{in_sh[15:8], 1'b0};
endmodule
