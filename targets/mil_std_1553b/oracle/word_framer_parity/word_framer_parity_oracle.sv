module word_framer_parity_oracle (
    input logic tx_data_kind,
    input logic [15:0] tx_word,
    input logic [19:0] rx_frame,
    output logic [19:0] tx_frame,
    output logic rx_data_kind, rx_sync_ok, rx_parity_ok,
    output logic [15:0] rx_word
);
    integer i;
    always_comb begin
        tx_frame[0] = 1;
        tx_frame[16:1] = tx_word;
        tx_frame[19:17] = 3'b110 ^ {3{tx_data_kind}};
        rx_word = 16'(rx_frame >> 1);
        rx_data_kind = 0;
        rx_sync_ok = 1;
        case (rx_frame[19:17])
            3'b001: rx_data_kind = 1;
            3'b110: rx_data_kind = 0;
            default: rx_sync_ok = 0;
        endcase
        rx_parity_ok = rx_frame[0];
        for (i = 0; i < 16; i = i + 1) begin
            tx_frame[0] = tx_frame[0] ^ tx_word[i];
            rx_parity_ok = rx_parity_ok ^ rx_word[i];
        end
    end
endmodule
