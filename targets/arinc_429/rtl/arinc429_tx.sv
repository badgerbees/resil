module arinc429_tx (
    input  logic        clk, rst_n, word_valid,
    input  logic [31:0] word_data,
    output logic        word_ready, tx_hi, tx_lo
`ifdef FORMAL
    , output wire [15:0] witness_progress
    , output wire [31:0] witness_word
`endif
);
    logic sending;
    logic [5:0] wait_null;
    logic [3:0] tick;
    logic [4:0] index;
    logic [31:0] held;
    wire [4:0] address = index < 8 ? 5'd7 - index : index;
    assign word_ready = !sending && wait_null == 0;
    assign tx_hi = sending && tick < 5 && held[address];
    assign tx_lo = sending && tick < 5 && !held[address];
    wire unused_input_parity = word_data[31];
`ifdef FORMAL
    assign witness_progress = {sending, wait_null, sending ? tick : 4'b0, sending ? index : 5'b0};
    assign witness_word = sending ? held : 32'b0;
`endif
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            sending   <= 0;
            wait_null <= 0;
            tick      <= 0;
            index     <= 0;
            held      <= 0;
        end else if (sending) begin
            if (tick == 9) begin
                tick <= 0;
                if (index == 31) begin
                    sending <= 0;
                    wait_null <= 39;
                end else index <= index + 1'b1;
            end else tick <= tick + 1'b1;
        end else if (wait_null != 0) begin
            wait_null <= wait_null - 1'b1;
        end else if (word_valid) begin
            held <= {~^word_data[30:0], word_data[30:0]};
            tick <= 0;
            index <= 0;
            sending <= 1;
        end
    end
endmodule
