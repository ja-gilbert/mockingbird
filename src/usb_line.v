// USB line unit for engine 0 (docs/isa-v1.md, "Line unit").
// Full-speed and low-speed NRZI, bit stuffing and packet boundaries.
// Packet interpretation and CRC checking belong to the engine program.

`default_nettype none

module usb_line (
    // ---- clock and configuration
    input  wire        clk,        // Core clock
    input  wire        rst_n,      // Active-low synchronous reset
    input  wire        on,         // LINECFG bit 0, holds unit in reset when low
    input  wire        low_speed,  // LINECFG bit 1, selects low-speed polarity
    input  wire [15:0] linediv,    // Bit clock increment and modulus

    // ---- physical line interface
    input  wire        dp,         // Synchronized D+
    input  wire        dm,         // Synchronized D-
    output reg         dp_out,     // Driven D+ level
    output reg         dm_out,     // Driven D- level
    output reg         sending,    // Unit owns both pads while high

    // ---- engine interface (reversed from engine.v)
    output reg  [7:0]  ln_byte,
    output reg         ln_waits,
    output reg         ln_ended,
    output reg         ln_held,
    input  wire        ln_take,
    input  wire        ln_clear,
    input  wire        ln_send,
    input  wire [7:0]  ln_wdata
);

    // ---- Fractional bit clock. One bit lasts MOD / INC core clocks.
    wire [7:0] inc     = linediv[15:8]; // phase increment per core clock
    wire [7:0] modulus = linediv[7:0];  // phase wraps at this value

    reg [7:0] phase;    // current position within a bit
    reg       dp_prev;  // D+ at the previous clock edge
    reg       dm_prev;  // D- at the previous clock edge

    // A falling edge on either line realigns the bit clock while not sending.
    wire fell = (dp_prev && !dp) || (dm_prev && !dm);

    // Count from zero on a received falling edge.
    wire [7:0] phase_base = (fell && !sending) ? 8'd0 : phase;

    // Keep the carry when the phase and increment exceed 255.
    wire [8:0] phase_sum = {1'b0, phase_base} + {1'b0, inc};

    // End of a bit when the accumulator reaches or passes MOD.
    wire bit_end = phase_sum >= {1'b0, modulus};

    // Half a bit, rounded down for an odd modulus.
    wire [7:0] half_mod  = modulus >> 1;

    // Upper bound of the sampling window, keeping the carry.
    wire [8:0] mid_limit = {1'b0, half_mod} + {1'b0, inc};

    // Sample once when the phase enters the middle of the bit.
    wire bit_mid = (phase_base >= half_mod) && ({1'b0, phase_base} < mid_limit);

    // A held byte starts a packet when the transmitter is idle.
    wire tx_start = ln_held && !sending;

    // ---- Bit clock and line history. Runs on every core clock.
    always @(posedge clk) begin
        if (!rst_n || !on) begin
            phase   <= 8'd0;
            dp_prev <= 1'b0;
            dm_prev <= 1'b0; // ON = 0 forgets the phase and both previous line levels.
        end else begin
            dp_prev <= dp;
            dm_prev <= dm; // Track both lines even while sending.
            if (tx_start)
                phase <= 8'd0; // Start the initial J bit with a fresh phase.
            else if (bit_end)
                phase <= phase_sum[7:0] - modulus; // Wrap once and retain the fractional remainder.
            else
                phase <= phase_sum[7:0]; // Advance towards the next bit boundary.
        end
    end

    // ---- Receiver: line level and NRZI decoding.
    reg level_prev; // resolved line level at the previous core clock
    reg seen;       // line level at the previous bit sample

    // Follow D+ except while both lines are high during a crossing.
    wire level = (dp && dm) ? level_prev : dp;

    // Both lines low mark SE0.
    wire se0 = !dp && !dm;

    // NRZI: an unchanged level is a one, a transition is a zero.
    wire rx_bit = (level == seen);

    // Sample at mid-bit unless transmitting or waiting to transmit.
    wire rx_sample = bit_mid && !sending && !ln_held;

    always @(posedge clk) begin
        if (!rst_n || !on) begin
            level_prev <= 1'b0;
            seen       <= 1'b0;
        end else begin
            level_prev <= level; // Keep tracking the resolved level even while sending.
            if (rx_sample)
                seen <= level; // Remember the sampled level, including SE0.
        end
    end

    // ---- Receiver: SYNC detection, bit unstuffing and byte assembly.
    reg       rx_packet; // currently receiving a packet
    reg [1:0] rx_zeros;  // consecutive zeros before SYNC, saturates at three
    reg [2:0] rx_ones;   // consecutive ones for bit unstuffing
    reg [2:0] rx_count;  // number of data bits collected in this byte, modulo eight
    reg [6:0] rx_shift;  // received bits assembled LSB first

    always @(posedge clk) begin
        if (!rst_n || !on) begin
            rx_packet <= 1'b0;
            rx_zeros  <= 2'd0;
            rx_ones   <= 3'd0;
            rx_count  <= 3'd0;
            rx_shift  <= 7'd0;
            ln_byte   <= 8'd0;
            ln_waits  <= 1'b0;
            ln_ended  <= 1'b0; // Reset the receiver, pending byte and packet-end indication.
        end else begin
            // Apply engine acknowledgements first so a new event wins on the same edge.
            if (ln_take)
                ln_waits <= 1'b0;
            if (ln_clear)
                ln_ended <= 1'b0;

            if (sending || ln_held) begin
                // Return to SYNC search while transmitting or holding a byte to send.
                rx_packet <= 1'b0;
                rx_zeros  <= 2'd0;
            end else if (rx_sample) begin
                if (!rx_packet) begin
                    if (se0) begin
                        // SE0 outside a packet breaks the zero run without reporting an end.
                        rx_zeros <= 2'd0;
                    end else if (!rx_bit) begin
                        // Saturate at three so a longer SYNC cannot wrap the counter.
                        if (rx_zeros < 2'd3)
                            rx_zeros <= rx_zeros + 2'd1;
                    end else begin
                        // A one after three or more zeros completes SYNC.
                        if (rx_zeros == 2'd3) begin
                            rx_packet <= 1'b1;
                            rx_ones   <= 3'd1;
                            rx_count  <= 3'd0;
                        end
                        rx_zeros <= 2'd0;
                    end
                end else if (se0) begin
                    // SE0 inside a packet ends reception and reports it to the engine.
                    rx_packet <= 1'b0;
                    ln_ended  <= 1'b1;
                end else if (rx_ones == 3'd6) begin
                    // After six consecutive ones, discard the stuffed zero.
                    rx_ones <= 3'd0;
                    if (rx_bit) begin
                        // A seventh consecutive one terminates the malformed packet.
                        rx_packet <= 1'b0;
                        ln_ended  <= 1'b1;
                    end
                end else begin
                    // Assemble received data LSB first, excluding stuffed bits.
                    rx_shift <= {rx_bit, rx_shift[6:1]};
                    rx_ones  <= rx_bit ? (rx_ones + 3'd1) : 3'd0;
                    rx_count <= rx_count + 3'd1;
                    if (rx_count == 3'd7) begin
                        // The eighth bit completes the byte and makes it available to RECV.
                        ln_byte  <= {rx_bit, rx_shift};
                        ln_waits <= 1'b1;
                    end
                end
            end
        end
    end

    // ---- Transmitter: byte holding register, NRZI and bit stuffing.
    reg [7:0] tx_hold;   // next byte supplied by SEND
    reg [7:0] tx_shift;  // current byte, transmitted LSB first
    reg [3:0] tx_left;   // data bits remaining in the current byte
    reg [2:0] tx_ones;   // consecutive ones transmitted
    reg [1:0] tx_eop;    // end-of-packet sequence position

    // End of packet drives SE0 for two bits, then J for one bit.
    localparam [1:0] TX_DATA  = 2'd0,
                     TX_SE0_A = 2'd1,
                     TX_SE0_B = 2'd2,
                     TX_J     = 2'd3;

    // J is D+ high at full speed and D- high at low speed.
    wire j_dp = !low_speed; // D+ idle level
    wire j_dm = low_speed;  // D- idle level

    // Take the first bit of a held byte without inserting a gap.
    wire tx_bit = (tx_left == 4'd0) ? tx_hold[0] : tx_shift[0];

    // ---- Transmitter: SEND fills HOLD on any core clock.
    // The lines change at transmission start and at bit boundaries.
    always @(posedge clk) begin
        if (!rst_n || !on) begin
            // Reset discards pending data and releases both pads.
            tx_hold  <= 8'd0;
            tx_shift <= 8'd0;
            tx_left  <= 4'd0;
            tx_ones  <= 3'd0;
            tx_eop   <= TX_DATA;
            ln_held  <= 1'b0;
            sending  <= 1'b0;
            dp_out   <= 1'b0;
            dm_out   <= 1'b0;
        end else begin
            if (ln_send) begin
                // SEND fills the holding register, even during an active packet.
                tx_hold <= ln_wdata;
                ln_held <= 1'b1;
            end

            if (tx_start) begin
                // Drive J for one bit before transmitting the first data bit.
                sending  <= 1'b1;
                dp_out   <= j_dp;
                dm_out   <= j_dm;
                // Move HOLD into the shift register and free it for the next SEND.
                tx_shift <= tx_hold;
                tx_left  <= 4'd8;
                ln_held  <= 1'b0;
                // Start each packet with a fresh bit-stuffing count.
                tx_ones  <= 3'd0;
                tx_eop   <= TX_DATA;
            end else if (sending && bit_end) begin
                // Advance the transmitter only at bit boundaries.
                case (tx_eop)
                    TX_DATA: begin
                        if (tx_ones == 3'd6) begin
                            // Insert a stuffed zero before consuming more data or ending the packet.
                            dp_out  <= !dp_out;
                            dm_out  <= !dm_out;
                            tx_ones <= 3'd0;
                        end else if (tx_left == 4'd0 && !ln_held) begin
                            // No byte follows: begin the first SE0 bit.
                            dp_out <= 1'b0;
                            dm_out <= 1'b0;
                            tx_eop <= TX_SE0_A;
                        end else begin
                            // NRZI: a one holds the levels, a zero toggles both lines.
                            if (tx_bit) begin
                                tx_ones <= tx_ones + 3'd1;
                            end else begin
                                dp_out  <= !dp_out;
                                dm_out  <= !dm_out;
                                tx_ones <= 3'd0;
                            end

                            if (tx_left == 4'd0) begin
                                // Bit 0 of HOLD goes out at this edge. Seven bits remain.
                                tx_shift <= tx_hold >> 1;
                                tx_left  <= 4'd7;
                                ln_held  <= 1'b0;
                            end else begin
                                // Consume one bit of the current byte.
                                tx_shift <= tx_shift >> 1;
                                tx_left  <= tx_left - 4'd1;
                            end
                        end
                    end

                    TX_SE0_A: begin
                        // Hold both lines low for the second SE0 bit.
                        tx_eop <= TX_SE0_B;
                    end

                    TX_SE0_B: begin
                        // Return to J for one bit before releasing the pads.
                        dp_out <= j_dp;
                        dm_out <= j_dm;
                        tx_eop <= TX_J;
                    end

                    TX_J: begin
                        // Release both pads after the final J bit.
                        sending <= 1'b0;
                        tx_eop  <= TX_DATA;
                    end
                endcase
            end
        end
    end

endmodule
