module word_framer_parity (
    input  logic        tx_data_kind,
    input  logic [15:0] tx_word,
    input  logic [19:0] rx_frame,
    output logic [19:0] tx_frame,
    output logic        rx_data_kind,
    output logic        rx_sync_ok,
    output logic        rx_parity_ok,
    output logic [15:0] rx_word
);
    assign tx_frame = {tx_data_kind ? 3'b001 : 3'b110, tx_word, ~^tx_word};
    assign rx_data_kind = rx_frame[19:17] == 3'b001;
    assign rx_sync_ok = rx_data_kind || rx_frame[19:17] == 3'b110;
    assign rx_parity_ok = ^rx_frame[16:0];
    assign rx_word = rx_frame[16:1];
endmodule
