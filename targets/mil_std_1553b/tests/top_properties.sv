module top_properties (
    input logic clk, rst_n, host_write, rx_line, rx_sync_mid, rx_sync_data,
    input logic [2:0] host_addr,
    input logic [15:0] host_wdata
);
    wire tx_enable, tx_line, tx_sync_mid, tx_parity_mid, received_word;
    wire unused_tx_sync_data;
    wire [15:0] unused_host_rdata, unused_received_payload;
    wire [2:0] events;
    mil_std_1553b_top dut (
        .clk, .rst_n, .host_write, .host_addr, .host_wdata, .host_rdata(unused_host_rdata),
        .rx_line, .rx_sync_mid, .rx_sync_data,
        .tx_line, .tx_enable, .tx_sync_mid, .tx_parity_mid, .tx_sync_data(unused_tx_sync_data),
        .events, .received_word, .received_payload(unused_received_payload)
    );
    reg started = 0;
    always @(posedge clk) begin
        started <= 1;
        if (!started) assume (!rst_n);
        if (started) begin
            if (!$past(rst_n)) assert (!tx_enable && !received_word && events == 0);
            assert (tx_enable || (!tx_line && !tx_sync_mid && !tx_parity_mid));
            assert (!(tx_sync_mid && tx_parity_mid));
            assert ($onehot0(events));
            cover (tx_enable);
        end
    end
endmodule
