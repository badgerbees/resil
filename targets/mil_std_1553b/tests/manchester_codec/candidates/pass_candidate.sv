module pass_candidate #(
    parameter logic INVERT_SECOND_HALF = 1'b1
) (
    input  logic clk,
    input  logic rst_n,
    input  logic tx_valid,
    input  logic tx_bit,
    output logic tx_manch,
    input  logic rx_manch,
    output logic rx_valid,
    output logic rx_bit
);
    logic [5:0] tx_left, rx_left;
    logic tx_latched, rx_first, rx_second;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            tx_left    <= '0;
            tx_latched <= 1'b0;
            tx_manch   <= 1'b0;
        end else if (tx_left != 0) begin
            tx_left  <= tx_left - 6'd1;
            tx_manch <= tx_latched ^ (INVERT_SECOND_HALF && tx_left <= 6'd24);
        end else begin
            tx_manch <= tx_bit & tx_valid;
            if (tx_valid) begin
                tx_left    <= 6'd47;
                tx_latched <= tx_bit;
            end
        end
    end

    always_ff @(posedge clk) begin
        rx_valid <= 1'b0;
        if (!rst_n) begin
            rx_left   <= '0;
            rx_first  <= 1'b0;
            rx_second <= 1'b0;
            rx_bit    <= 1'b0;
        end else if (rx_left == 0) begin
            if (rx_manch) rx_left <= 6'd47;
        end else begin
            rx_left <= rx_left - 6'd1;
            if (rx_left == 6'd37) rx_first <= rx_manch;
            if (rx_left == 6'd13) rx_second <= rx_manch;
            if (rx_left == 6'd1 && rx_first != rx_second) begin
                rx_left  <= 6'd48;
                rx_valid <= 1'b1;
                rx_bit   <= rx_first;
            end
        end
    end
endmodule
