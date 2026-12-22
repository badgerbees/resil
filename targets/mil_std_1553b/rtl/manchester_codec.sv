module manchester_codec (
    input  logic clk,
    input  logic rst_n,
    input  logic tx_valid,
    input  logic tx_bit,
    output logic tx_manch,
    input  logic rx_manch,
    output logic rx_valid,
    output logic rx_bit
);

    logic [5:0] tx_remaining;
    logic       tx_data;
    logic       rx_active;
    logic [5:0] rx_phase;
    logic       rx_first_half, rx_second_half;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            tx_remaining <= 6'd0;
            tx_data      <= 1'b0;
            tx_manch     <= 1'b0;
        end else if (tx_remaining != 6'd0) begin
            tx_remaining <= tx_remaining - 6'd1;
            if (tx_remaining == 6'd24)
                tx_manch <= ~tx_data;
        end else if (tx_valid) begin
            tx_remaining <= 6'd47;
            tx_data      <= tx_bit;
            tx_manch     <= tx_bit;
        end else begin
            tx_manch <= 1'b0;
        end
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            rx_active     <= 1'b0;
            rx_phase      <= 6'd0;
            rx_first_half <= 1'b0;
            rx_second_half <= 1'b0;
            rx_valid      <= 1'b0;
            rx_bit        <= 1'b0;
        end else begin
            rx_valid <= 1'b0;

            if (!rx_active) begin
                if (rx_manch) begin
                    rx_active <= 1'b1;
                    rx_phase  <= 6'd1;
                end
            end else if (rx_phase == 6'd47) begin
                rx_phase <= 6'd0;
                if (rx_first_half != rx_second_half) begin
                    rx_bit   <= rx_first_half;
                    rx_valid <= 1'b1;
                end else begin
                    rx_active <= 1'b0;
                end
            end else begin
                rx_phase <= rx_phase + 6'd1;
                if (rx_phase == 6'd11)
                    rx_first_half <= rx_manch;
                if (rx_phase == 6'd35)
                    rx_second_half <= rx_manch;
            end
        end
    end

endmodule
