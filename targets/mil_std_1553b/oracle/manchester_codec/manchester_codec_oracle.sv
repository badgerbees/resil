module manchester_codec_oracle (
    input  logic clk,
    input  logic rst_n,
    input  logic tx_valid,
    input  logic tx_bit,
    output logic tx_manch,
    input  logic rx_manch,
    output logic rx_valid,
    output logic rx_bit
);
    logic tx_active, tx_data;
    logic [5:0] tx_phase;
    logic rx_active, rx_first, rx_second;
    logic [5:0] rx_phase;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            tx_active <= 1'b0;
            tx_data   <= 1'b0;
            tx_phase  <= 6'd0;
            tx_manch  <= 1'b0;
        end else if (tx_active) begin
            tx_manch <= tx_phase < 6'd24 ? tx_data : ~tx_data;
            tx_phase <= tx_phase + 6'd1;
            if (tx_phase == 6'd47) tx_active <= 1'b0;
        end else begin
            tx_manch <= tx_valid && tx_bit;
            if (tx_valid) begin
                tx_active <= 1'b1;
                tx_data   <= tx_bit;
                tx_phase  <= 6'd1;
            end
        end
    end

    always_ff @(posedge clk) begin
        rx_valid <= 1'b0;
        if (!rst_n) begin
            rx_active <= 1'b0;
            rx_phase  <= 6'd0;
            rx_first  <= 1'b0;
            rx_second <= 1'b0;
            rx_bit    <= 1'b0;
        end else if (!rx_active) begin
            if (rx_manch) begin
                rx_active <= 1'b1;
                rx_phase  <= 6'd1;
            end
        end else begin
            rx_phase <= rx_phase + 6'd1;
            case (rx_phase)
                6'd11: rx_first <= rx_manch;
                6'd35: rx_second <= rx_manch;
                6'd47: begin
                    if (rx_first != rx_second) begin
                        rx_valid <= 1'b1;
                        rx_bit   <= rx_first;
                        rx_phase <= 6'd0;
                    end else begin
                        rx_active <= 1'b0;
                    end
                end
                default: begin end
            endcase
        end
    end
endmodule
