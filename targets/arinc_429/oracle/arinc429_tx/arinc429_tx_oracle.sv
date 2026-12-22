module arinc429_tx_oracle (
    input logic clk, rst_n, word_valid,
    input logic [31:0] word_data,
    output logic word_ready, tx_hi, tx_lo,
    output wire [15:0] witness_progress,
    output wire [31:0] witness_word
);
    reg [31:0] stream;
    reg [3:0] slot;
    reg [4:0] bit_number;
    reg [5:0] idle_slots;
    reg emitting;
    genvar label_bit;
    wire [7:0] label_wire, label_host;
    generate for (label_bit=0; label_bit<8; label_bit=label_bit+1) begin : label_order
        assign label_wire[label_bit] = word_data[7-label_bit];
        assign label_host[label_bit] = stream[7-label_bit];
    end endgenerate
    assign witness_progress = {emitting, idle_slots, emitting ? slot : 4'b0, emitting ? bit_number : 5'b0};
    assign witness_word = emitting ? {stream[31:8], label_host} : 32'b0;
    always_comb begin
        word_ready = !(emitting || idle_slots != 0);
        {tx_hi, tx_lo} = 2'b00;
        if (emitting && slot <= 4) {tx_hi, tx_lo} = stream[bit_number] ? 2'b10 : 2'b01;
    end
    always @(posedge clk) begin
        if (!rst_n) begin
            {emitting, stream, idle_slots, slot, bit_number} <= '0;
        end else if (word_valid && word_ready) begin
            stream <= {(^word_data[30:0]) ^ 1'b1, word_data[30:8], label_wire};
            emitting <= 1;
            slot <= 0;
            bit_number <= 0;
        end else if (emitting) begin
            slot <= (slot == 9) ? 4'd0 : slot + 4'd1;
            if (slot == 9) begin
                bit_number <= bit_number + 5'd1;
                if (bit_number == 31) begin
                    emitting <= 0;
                    idle_slots <= 39;
                end
            end
        end else if (idle_slots != 0) idle_slots <= idle_slots - 6'd1;
    end
endmodule
