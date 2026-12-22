module mil_std_1553b_link (
    input logic clk, rst_n, bc_write, rt_write, mute_rt, corrupt_data,
    input logic [2:0] bc_addr, rt_addr,
    input logic [15:0] bc_wdata, rt_wdata,
    output wire [15:0] bc_rdata, rt_rdata,
    output wire [2:0] bc_events, rt_events,
    output wire bc_sync, bc_mid, bc_kind, rt_sync, rt_word_strobe,
    output wire [15:0] rt_word,
    output wire bc_line, rt_line
);
    wire unused_bc_enable, unused_rt_enable, unused_rt_kind;
    wire unused_rt_mid, unused_bc_word_strobe;
    wire [15:0] unused_bc_word;

    mil_std_1553b_top bc (
        .clk, .rst_n, .host_write(bc_write), .host_addr(bc_addr), .host_wdata(bc_wdata), .host_rdata(bc_rdata),
        .rx_line(rt_line && !mute_rt), .rx_sync_mid(rt_sync && !mute_rt), .rx_sync_data(1'b0),
        .tx_line(bc_line), .tx_enable(unused_bc_enable), .tx_sync_mid(bc_sync), .tx_sync_data(bc_kind),
        .tx_parity_mid(bc_mid), .events(bc_events), .received_word(unused_bc_word_strobe), .received_payload(unused_bc_word)
    );
    mil_std_1553b_top rt (
        .clk, .rst_n, .host_write(rt_write), .host_addr(rt_addr), .host_wdata(rt_wdata), .host_rdata(rt_rdata),
        .rx_line(bc_line ^ corrupt_data), .rx_sync_mid(bc_sync), .rx_sync_data(bc_kind),
        .tx_line(rt_line), .tx_enable(unused_rt_enable), .tx_sync_mid(rt_sync), .tx_sync_data(unused_rt_kind),
        .tx_parity_mid(unused_rt_mid), .events(rt_events), .received_word(rt_word_strobe), .received_payload(rt_word)
    );
endmodule
