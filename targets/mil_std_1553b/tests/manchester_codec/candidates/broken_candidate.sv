module broken_candidate (
    input  logic clk,
    input  logic rst_n,
    input  logic tx_valid,
    input  logic tx_bit,
    output logic tx_manch,
    input  logic rx_manch,
    output logic rx_valid,
    output logic rx_bit
);
    pass_candidate #(.INVERT_SECOND_HALF(1'b0)) codec (
        .clk, .rst_n, .tx_valid, .tx_bit, .tx_manch, .rx_manch, .rx_valid, .rx_bit
    );
endmodule
