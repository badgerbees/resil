module codec_formal (
    input clk,
    input rst_n,
    input rx_manch,
    input tx_valid,
    input tx_bit
);
    wire expected_tx_manch, expected_rx_valid, expected_rx_bit;
    wire observed_tx_manch, observed_rx_valid, observed_rx_bit;

    manchester_codec_oracle reference (
        .clk, .rst_n, .rx_manch, .tx_valid, .tx_bit,
        .tx_manch(expected_tx_manch), .rx_valid(expected_rx_valid), .rx_bit(expected_rx_bit)
    );
    `CANDIDATE_TOP candidate (
        .clk, .rst_n, .rx_manch, .tx_valid, .tx_bit,
        .tx_manch(observed_tx_manch), .rx_valid(observed_rx_valid), .rx_bit(observed_rx_bit)
    );

    reg past_valid = 1'b0;
    reg saw_tx_high = 1'b0;
`ifdef FORMAL_COVER
    reg [6:0] edge_number = 0;
    always @(posedge clk) begin
        edge_number <= edge_number + 1'b1;
        // One complete TX bit and an aligned RX stream carrying 1 then 0.
        // These constraints apply only to reachability, never equivalence.
        assume (rst_n == (edge_number != 0));
        assume (tx_valid == (edge_number == 1));
        assume (tx_bit);
        assume (rx_manch == ((edge_number >= 1 && edge_number <= 24) ||
                             (edge_number >= 73 && edge_number <= 96)));
    end
`endif
    always @(posedge clk) begin
        past_valid <= 1'b1;
        if (!past_valid) assume (!rst_n);

        if (past_valid) begin
            same_tx: assert (observed_tx_manch == expected_tx_manch);
            same_rx_valid: assert (observed_rx_valid == expected_rx_valid);
            same_rx_bit: assert (observed_rx_bit == expected_rx_bit);

            if (!$past(rst_n)) begin
                reset_clears: assert ({observed_tx_manch, observed_rx_valid, observed_rx_bit} == 3'b000);
            end
            if ($past(observed_rx_valid)) begin
                rx_pulses: assert (!observed_rx_valid);
            end

            reset_exit: cover (!$past(rst_n) && rst_n);
            tx_active: cover (observed_tx_manch);
            tx_falls: cover (saw_tx_high && !observed_tx_manch && rst_n && $past(rst_n));
            rx_one: cover (observed_rx_valid && observed_rx_bit);
            rx_zero: cover (observed_rx_valid && !observed_rx_bit);
            if (observed_tx_manch) saw_tx_high <= 1'b1;
            if (!rst_n) saw_tx_high <= 1'b0;
        end
    end
endmodule
