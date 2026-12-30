// UART bridge supports one active and one pending response
// Supports the required 64-command bursts; simulation demonstrated
// 177 consecutive commands at +0.5% PC baud rate.
// A response arriving when both slots are occupied is dropped.

module arty_top(
    input wire CLK100MHZ,
    input wire ck_rst,
    input wire [3:0] sw,
    output wire [3:0] led,
    input wire uart_txd_in,
    output wire uart_rxd_out,
    inout wire [7:0] ja,
    input wire host_cs_n,
    input wire host_mosi,
    input wire host_sck,
    input wire host_rst_n,
    output wire host_miso,
    input wire [4:0] jc,
    output wire [6:0] jd,
    output wire qspi_cs, 
    output wire qspi_sck,
    output wire qspi_mosi,
    output wire qspi_wp_n,
    output wire qspi_hold_n,
    input wire qspi_miso,
    output wire eth_mdc,
    output wire eth_rstn,
    output wire eth_ref_clk,
    inout wire eth_mdio
);

reg clk_div = 1'b0;
wire clk_50;

always @(posedge CLK100MHZ) begin
    clk_div <= ~clk_div;
end

BUFG u_clk_buf(
    .I(clk_div),
    .O(clk_50)
);

(* ASYNC_REG = "TRUE" *) reg [1:0] ck_rst_sync = 2'b11;
(* ASYNC_REG = "TRUE" *) reg [1:0] host_rst_n_sync = 2'b11;
(* ASYNC_REG = "TRUE" *) reg [1:0] sw3_sync = 2'b00;

always @(posedge clk_50) begin
    ck_rst_sync <= {ck_rst_sync[0], ck_rst};
    host_rst_n_sync <= {host_rst_n_sync[0], host_rst_n};
    sw3_sync <= {sw3_sync[0], sw[3]};
end

reg [6:0] reset_count = 7'd64;
reg rst_n = 1'b0;
wire break_rst_req;

always @(posedge clk_50) begin
    if (!ck_rst_sync[1]) begin
        reset_count <= 7'd64;
        rst_n <= 1'b0;
    end else if (sw3_sync[1] && !host_rst_n_sync[1]) begin
        reset_count <= 7'd64;
        rst_n <= 1'b0;
    end else if (break_rst_req) begin
        reset_count <= 7'd64;
        rst_n <= 1'b0;
    end else if (reset_count != 7'd0) begin
        reset_count <= reset_count - 7'd1;
        rst_n <= (reset_count == 7'd1);
    end else begin
        rst_n <= 1'b1;
    end
end

// Instantiate Mockingbird
wire [7:0] ui_in;
wire [7:0] uo_out;
wire [7:0] uio_in;
wire [7:0] uio_out;
wire [7:0] uio_oe;

tt_um_ja_gilbert_mockingbird chip (
    .ui_in(ui_in),
    .uo_out(uo_out),
    .uio_in(uio_in),
    .uio_out(uio_out),
    .uio_oe(uio_oe),
    .ena(1'b1),
    .clk(clk_50),
    .rst_n(rst_n)
);

localparam [1:0] RX_IDLE = 2'd0,
                 RX_START = 2'd1,
                 RX_DATA = 2'd2,
                 RX_STOP = 2'd3;

(* ASYNC_REG = "TRUE" *) reg [1:0] uart_rx_sync = 2'b11;
reg [1:0] rx_state;
reg [5:0] rx_count;
reg [2:0] rx_bit;
reg [7:0] rx_data;
reg       rx_valid;

always @(posedge clk_50) begin
    uart_rx_sync <= {uart_rx_sync[0], sw[0] ? 1'b1 : uart_txd_in};
end

// UART Receiver FSM
always @(posedge clk_50) begin
    if (!rst_n) begin
        rx_state <= RX_IDLE;
        rx_count <= 6'd0;
        rx_bit <= 3'd0;
        rx_data <= 8'd0;
        rx_valid <= 1'b0;
    end else begin
        rx_valid <= 1'b0;
        
        case (rx_state)
            RX_IDLE: begin
                if (!uart_rx_sync[1]) begin
                    rx_count <= 6'd0;
                    rx_bit <= 3'd0;
                    rx_state <= RX_START;
                end
            end

            RX_START: begin
                if(rx_count == 6'd24) begin
                    rx_count <= 6'd0;
                    if (!uart_rx_sync[1]) begin
                        rx_state <= RX_DATA;
                    end else begin
                        rx_state <= RX_IDLE;
                    end
                end else begin
                    rx_count <= rx_count + 6'd1;
                end
            end

            RX_DATA: begin
                if (rx_count == 6'd49) begin
                    rx_data[rx_bit] <= uart_rx_sync[1];
                    rx_count <= 6'd0;
                    if (rx_bit == 3'd7) begin
                        rx_state <= RX_STOP;
                    end else begin
                        rx_bit <= rx_bit + 3'd1;
                    end
                end else begin
                    rx_count <= rx_count + 6'd1;
                end
            end

            RX_STOP: begin
                if (rx_count == 6'd49) begin
                    if (uart_rx_sync[1]) begin
                        rx_valid <= 1'b1;
                    end
                    rx_count <= 6'd0;
                    rx_state <= RX_IDLE;
                end else begin
                    rx_count <= rx_count + 6'd1;
                end
            end

            default: begin
                rx_state <= RX_IDLE;
            end
        endcase
    end
end

localparam [12:0] BREAK_THRESHOLD = 13'd5000;

reg [12:0] break_count = 13'd0;
wire uart_break = (break_count == BREAK_THRESHOLD);

// NOT reset by rst_n so a break can hold/trigger reset
always @(posedge clk_50) begin
    if (uart_rx_sync[1]) begin
        break_count <= 13'd0;
    end else if (break_count < BREAK_THRESHOLD) begin
        break_count <= break_count + 13'd1;
    end
end

// A qualified break reload signal for the reset counter
assign break_rst_req = uart_break && !sw3_sync[1];

// Command assembly

reg [23:0] cmd_data;
reg [1:0] cmd_byte_count;
reg cmd_valid;

always @(posedge clk_50) begin
    if (!rst_n) begin
        cmd_data <= 24'd0;
        cmd_byte_count <= 2'd0;
        cmd_valid <= 1'b0;
    end else begin
        cmd_valid <= 1'b0;

        if (rx_valid) begin
            cmd_data <= {cmd_data[15:0], rx_data};
            if (cmd_byte_count == 2'd2) begin
                cmd_valid <= 1'b1;
                cmd_byte_count <= 2'd0;
            end else begin
                cmd_byte_count <= cmd_byte_count + 2'd1;
            end
        end
    end
end

// SPI host controller 
localparam [1:0] SPI_IDLE = 2'd0,
                 SPI_LOW = 2'd1,
                 SPI_HIGH = 2'd2,
                 SPI_GAP = 2'd3;

reg [1:0] spi_state;
reg [2:0] spi_count;
reg [4:0] spi_bit;
reg [23:0] spi_tx_data;
reg [23:0] spi_rx_data;
reg spi_cs_n = 1'b1;
reg spi_sck = 1'b0;
reg spi_mosi = 1'b0;
reg spi_resp_valid;

// SPI FSM implementation
always @(posedge clk_50) begin
    if (!rst_n) begin
        spi_state <= SPI_GAP;
        spi_count <= 3'd0;
        spi_bit <= 5'd23;
        spi_tx_data <= 24'd0;
        spi_rx_data <= 24'd0;
        spi_cs_n <= 1'b1;
        spi_sck <= 1'b0;
        spi_mosi <= 1'b0;
        spi_resp_valid <= 1'b0;
    end else begin
        spi_resp_valid <= 1'b0;

        case (spi_state)
        SPI_IDLE: begin
            if (cmd_valid) begin
                spi_tx_data <= cmd_data;
                spi_rx_data <= 24'd0;
                spi_bit <= 5'd23;
                spi_count <= 3'd0;
                spi_cs_n <= 1'b0;
                spi_mosi <= cmd_data[23];
                spi_state <= SPI_LOW;
            end
        end

        SPI_LOW: begin
            if (spi_count == 3'd7) begin
                spi_sck <= 1'b1;
                spi_rx_data[spi_bit] <= uo_out[7];
                spi_count <= 3'd0;
                spi_state <= SPI_HIGH;
            end else begin
                spi_count <= spi_count + 3'd1;
            end
        end

        SPI_HIGH: begin 
            if (spi_count == 3'd7) begin
                spi_sck <= 1'b0;
                spi_count <= 3'd0;
                if (spi_bit == 5'd0) begin
                    spi_cs_n <= 1'b1;
                    spi_resp_valid <= 1'b1;
                    spi_state <= SPI_GAP;
                end else begin
                    spi_bit <= spi_bit - 5'd1;
                    spi_mosi <= spi_tx_data[spi_bit - 5'd1];
                    spi_state <= SPI_LOW;
                end
            end else begin
                spi_count <= spi_count + 3'd1;
            end
        end

        SPI_GAP: begin
            spi_cs_n <= 1'b1;
            spi_sck <= 1'b0;
            if (spi_count == 3'd7) begin
                spi_count <= 3'd0;
                spi_state <= SPI_IDLE;
            end else begin
                spi_count <= spi_count + 3'd1;
            end
        end

        default: begin
            spi_state <= SPI_GAP;
        end
        endcase
    end
end

// UART Transmitter

localparam [1:0] TX_IDLE = 2'd0,
                 TX_START = 2'd1,
                 TX_DATA = 2'd2,
                 TX_STOP = 2'd3;

reg [23:0] tx_pending_data;
reg        tx_pending_valid;
reg [23:0] tx_data;
reg [1:0] tx_state;
reg [5:0] tx_count;
reg [1:0] tx_byte;
reg [2:0] tx_bit;
reg       tx_line = 1'b1;

// Response buffer
wire tx_take = (tx_state == TX_IDLE) && tx_pending_valid;

always @(posedge clk_50) begin
    if (!rst_n) begin
        tx_pending_data <= 24'd0;
        tx_pending_valid <= 1'b0;
    end else begin
        if (spi_resp_valid && (!tx_pending_valid || tx_take)) begin
            tx_pending_data <= spi_rx_data;
            tx_pending_valid <= 1'b1;
        end else if (tx_take) begin
            tx_pending_valid <= 1'b0;
        end
    end
end

// UART Transmitter FSM implementation
always @(posedge clk_50) begin
    if (!rst_n) begin
        tx_state <= TX_IDLE;
        tx_count <= 6'd0;
        tx_byte <= 2'd2;
        tx_bit <= 3'd0;
        tx_data <= 24'd0;
        tx_line <= 1'b1;
    end else begin
        case (tx_state)
        TX_IDLE: begin
            tx_line <= 1'b1;
            if (tx_take) begin
                tx_data <= tx_pending_data;
                tx_byte <= 2'd2;
                tx_bit <= 3'd0;
                tx_count <= 6'd0;
                tx_line <= 1'b0;
                tx_state <= TX_START;
            end
        end

        TX_START: begin
            if (tx_count == 6'd49) begin
                tx_count <= 6'd0;
                tx_line <= tx_data[8 * tx_byte];
                tx_state <= TX_DATA;
            end else begin
                tx_count <= tx_count + 6'd1;
            end
        end
        
        TX_DATA: begin
            if (tx_count == 6'd49) begin
                tx_count <= 6'd0;
                if (tx_bit == 3'd7) begin
                    tx_line <= 1'b1;
                    tx_state <= TX_STOP;
                end else begin
                    tx_bit <= tx_bit + 3'd1;
                    tx_line <= tx_data[8 * tx_byte + tx_bit + 1];
                end
            end else begin
                tx_count <= tx_count + 6'd1;
            end
        end

        TX_STOP: begin
            if (tx_count == 6'd49) begin
                tx_count <= 6'd0;
                if (tx_byte == 2'd0) begin
                    tx_state <= TX_IDLE;
                end else begin
                    tx_byte <= tx_byte - 2'd1;
                    tx_bit <= 3'd0;
                    tx_line <= 1'b0;
                    tx_state <= TX_START;
                end
            end else begin
                tx_count <= tx_count + 6'd1;
            end
        end
        
        default: begin
            tx_state <= TX_IDLE; 
            tx_count <= 6'd0;
            tx_byte <= 2'd2;
            tx_bit <= 3'd0;
            tx_line <= 1'b1;
        end
        endcase
    end
end

// SPI host interface and Pmod outputs
// Host selection switches are changed only while the chip is idle.
// Pin routing uses sw[3] directly; reset logic uses synchronized sw3_sync[1].
assign ui_in[5] = sw[3] ? host_cs_n : spi_cs_n;
assign ui_in[6] = sw[3] ? host_sck  : spi_sck;
assign ui_in[7] = sw[3] ? host_mosi : spi_mosi;

assign host_miso = uo_out[7];
assign jd = uo_out[6:0];

// UART and dedicated inputs
assign ui_in[0] = sw[1] ? qspi_miso : jc[0];
assign ui_in[1] = sw[0] ? uart_txd_in : jc[1];
assign uart_rxd_out = sw[0] ? uo_out[0] : tx_line;

assign ui_in[4:2] = jc[4:2];

// Onboard SPI flash
assign qspi_cs   = sw[1] ? uo_out[2] : 1'b1;
assign qspi_sck  = sw[1] ? uo_out[3] : 1'b0;
assign qspi_mosi = sw[1] ? uo_out[4] : 1'b0;

assign qspi_wp_n   = 1'b1;
assign qspi_hold_n = 1'b1;

// Bidirectional Pads 1-7 (Three-State Buffers)
genvar i;
generate
    for (i = 1; i < 8; i = i + 1) begin : gen_uio_pads
        assign ja[i] = uio_oe[i] ? uio_out[i] : 1'bz;
        assign uio_in[i] = ja[i];
    end
endgenerate

// Bidirectional Pad 0 (Pmod JA vs. Ethernet PHY MDIO)

assign ja[0] = (!sw[2] && uio_oe[0]) ? uio_out[0] : 1'bz;
assign eth_mdio = (sw[2] && uio_oe[0]) ? uio_out[0] : 1'bz;
assign uio_in[0] = sw[2] ? eth_mdio : ja[0];
assign eth_mdc = sw[2] ? uo_out[2] : 1'b0;

// Ethernet PHY 25 MHz Reference Clock and Reset
reg eth_clk_div = 1'b0;

always @(posedge clk_50) begin
    eth_clk_div <= ~eth_clk_div;
end

assign eth_ref_clk = eth_clk_div;
assign eth_rstn = rst_n;

// LED Indicators
reg [25:0] heartbeat_count = 26'd0;
reg [22:0] uart_led_count;
reg [22:0] spi_led_count;

always @(posedge clk_50) begin
    heartbeat_count <= heartbeat_count + 26'd1;
end

always @(posedge clk_50) begin
    if (!rst_n) begin
        uart_led_count <= 23'd0;
        spi_led_count <= 23'd0;
    end else begin
        if (rx_valid) begin
            uart_led_count <= 23'd5_000_000;
        end else if (uart_led_count > 23'd0) begin
            uart_led_count <= uart_led_count - 23'd1;
        end

        if (spi_resp_valid) begin
            spi_led_count <= 23'd5_000_000;
        end else if (spi_led_count > 23'd0) begin
            spi_led_count <= spi_led_count - 23'd1;
        end
    end
end

assign led[0] = heartbeat_count[25];
assign led[1] = rst_n;
assign led[2] = (uart_led_count != 23'd0);
assign led[3] = (spi_led_count != 23'd0);

endmodule
