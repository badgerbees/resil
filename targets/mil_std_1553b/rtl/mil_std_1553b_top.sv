module mil_std_1553b_top (
    input  logic        clk, rst_n,
    input  logic        host_write,
    input  logic [2:0]  host_addr,
    input  logic [15:0] host_wdata,
    output logic [15:0] host_rdata,
    input  logic        rx_line, rx_sync_mid, rx_sync_data,
    output logic        tx_line, tx_enable, tx_sync_mid, tx_sync_data,
    output logic        tx_parity_mid,
    output logic [2:0]  events,
    output logic        received_word,
    output logic [15:0] received_payload
);
    logic bc_mode, start, addressed, supported;
    logic [4:0] rt_address;
    logic [15:0] command, payload, send_word;
    logic send, send_data_kind, rx_data_kind, sync_ok, parity_ok;
    logic [19:0] outgoing, incoming, latched_frame;

    csr_regfile regs (
        .clk, .rst_n, .write_en(host_write), .host_addr, .host_wdata, .events,
        .rx_command(received_payload), .host_rdata, .rt_address, .bc_mode, .start,
        .command, .payload, .addressed, .supported
    );
    word_framer_parity framer (
        .tx_data_kind(send_data_kind), .tx_word(send_word), .rx_frame(incoming),
        .tx_frame(outgoing), .rx_data_kind, .rx_sync_ok(sync_ok), .rx_parity_ok(parity_ok),
        .rx_word(received_payload)
    );
    logic tx_done;
    bc_rt_fsm control (
        .clk, .rst_n, .bc_mode, .start, .rt_address, .command, .payload, .addressed, .supported,
        .rx_word_strobe(received_word), .rx_data_kind, .rx_good(sync_ok && parity_ok),
        .status_sync_mid(rx_sync_mid && !rx_sync_data), .rx_status_rt(received_payload[15:11]),
        .rx_message_error(received_payload[10]),
        .tx_done, .tx_parity_mid, .tx_request(send), .tx_data_kind(send_data_kind),
        .tx_word(send_word), .events
    );

    // The digital TX path emits the sync waveform, then uses the proved
    // Manchester codec for the 17 payload/parity bits.
    logic tx_sync, encoded;
    logic [7:0] sync_age;
    logic [5:0] bit_cycle;
    logic [4:0] bit_index;
    wire unused_rx_valid, unused_rx_bit, unused_tx_manch;
    wire bit_start = tx_enable && !tx_sync && bit_cycle == 0;
    assign tx_sync_data = latched_frame[19:17] == 3'b001;
    assign tx_sync_mid = tx_enable && tx_sync && sync_age == 72;
    assign tx_parity_mid = tx_enable && !tx_sync && bit_index == 16 && bit_cycle == 24;
    assign tx_line = tx_enable && (tx_sync ? (latched_frame[19] ^ (sync_age >= 72)) : encoded);
    assign tx_done = tx_enable && !tx_sync && bit_index == 16 && bit_cycle == 47;
    manchester_codec tx_codec (
        .clk, .rst_n, .tx_valid(bit_start), .tx_bit(latched_frame[16 - bit_index]), .tx_manch(encoded),
        .rx_manch(1'b0), .rx_valid(unused_rx_valid), .rx_bit(unused_rx_bit)
    );
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            tx_enable     <= 1'b0;
            tx_sync       <= 1'b0;
            sync_age      <= '0;
            bit_index     <= '0;
            bit_cycle     <= '0;
            latched_frame <= '0;
        end else if (!tx_enable && send) begin
            tx_enable     <= 1'b1;
            tx_sync       <= 1'b1;
            sync_age      <= '0;
            bit_index     <= '0;
            bit_cycle     <= '0;
            latched_frame <= outgoing;
        end else if (tx_enable && tx_sync) begin
            if (sync_age == 143) tx_sync <= 1'b0;
            else sync_age <= sync_age + 1'b1;
        end else if (tx_enable) begin
            if (tx_done) tx_enable <= 1'b0;
            else if (bit_cycle == 47) begin
                bit_cycle <= '0;
                bit_index <= bit_index + 1'b1;
            end else bit_cycle <= bit_cycle + 1'b1;
        end
    end

    // The receive interface supplies a qualified digital sync midpoint.
    // The final 48 sync clocks seed alignment in the codec ahead of the payload.
    logic receiving, rx_kind, decoded_valid, decoded;
    logic [9:0] rx_age;
    logic [4:0] received_bits;
    logic [15:0] shift;
    wire aligned_line = rx_age < 72 ? (rx_age >= 24 && rx_age < 48) : rx_line;
    manchester_codec rx_codec (
        .clk, .rst_n(rst_n && receiving), .tx_valid(1'b0), .tx_bit(1'b0), .tx_manch(unused_tx_manch),
        .rx_manch(aligned_line), .rx_valid(decoded_valid), .rx_bit(decoded)
    );
    always_ff @(posedge clk) begin
        received_word <= 1'b0;
        if (!rst_n) begin
            receiving     <= 1'b0;
            rx_kind       <= 1'b0;
            rx_age        <= '0;
            received_bits <= '0;
            shift         <= '0;
            incoming      <= '0;
        end else if (!receiving) begin
            if (rx_sync_mid) begin
                receiving     <= 1'b1;
                rx_kind       <= rx_sync_data;
                rx_age        <= 10'd1;
                received_bits <= '0;
                shift         <= '0;
            end
        end else begin
            rx_age <= rx_age + 1'b1;
            if (decoded_valid && rx_age > 73) begin
                if (received_bits == 16) begin
                    incoming <= {rx_kind ? 3'b001 : 3'b110, shift, decoded};
                    received_word <= 1'b1;
                    receiving <= 1'b0;
                end else begin
                    shift <= {shift[14:0], decoded};
                    received_bits <= received_bits + 1'b1;
                end
            end else if (rx_age == 900) begin
                // Invalid Manchester framing produces a failed receive event.
                incoming <= '0;
                received_word <= 1'b1;
                receiving <= 1'b0;
            end
        end
    end
endmodule
