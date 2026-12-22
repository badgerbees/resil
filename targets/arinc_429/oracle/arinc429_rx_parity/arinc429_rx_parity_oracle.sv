module arinc429_rx_parity_oracle (
    input logic clk, rst_n, rx_hi, rx_lo,
    output logic word_valid,
    output logic [31:0] word_data,
    output logic parity_err, line_err,
    output wire [16:0] witness_progress,
    output wire [31:0] witness_word
);
    reg [31:0] wire_word;
    reg [3:0] cell_age;
    reg [4:0] cell_number;
    reg [5:0] gap;
    reg assembling, is_one;
    wire [1:0] line = {rx_hi, rx_lo};
    wire symbol = line == 2'b10 || line == 2'b01;
    wire [1:0] pulse = is_one ? 2'b10 : 2'b01;
    wire slot_ok = cell_age == 0 ? symbol : cell_age <= 4 ? line == pulse : line == 0;
    wire [31:0] host_word = {wire_word[31:8], wire_word[0], wire_word[1], wire_word[2], wire_word[3],
                             wire_word[4], wire_word[5], wire_word[6], wire_word[7]};
    assign witness_progress = {assembling, assembling ? 6'b0 : gap, assembling ? cell_age : 4'b0,
                               assembling ? cell_number : 5'b0, assembling && is_one};
    assign witness_word = assembling ? host_word : 32'b0;
    always @(posedge clk) begin
        {word_valid, parity_err, line_err} <= 0;
        if (!rst_n) begin
            assembling  <= 0;
            wire_word   <= 0;
            cell_age    <= 0;
            cell_number <= 0;
            is_one      <= 0;
            word_data   <= 0;
            gap <= 40;
        end else if (assembling && slot_ok) begin
            cell_age <= cell_age == 9 ? 4'd0 : cell_age + 4'd1;
            if (cell_age == 0) begin
                is_one <= line == 2'b10;
                wire_word[cell_number] <= line == 2'b10;
            end
            if (cell_age == 9) begin
                cell_number <= cell_number + 5'd1;
                if (cell_number == 31) begin
                    assembling <= 0;
                    gap <= 0;
                    if (^wire_word) begin
                        word_valid <= 1;
                        word_data <= host_word;
                    end else parity_err <= 1;
                end
            end
        end else if (!assembling && line == 0) begin
            gap <= gap == 40 ? gap : gap + 6'd1;
        end else if (!assembling && gap == 40 && symbol) begin
            assembling <= 1;
            cell_age <= 1;
            cell_number <= 0;
            is_one <= line == 2'b10;
            wire_word <= {31'b0, line == 2'b10};
        end else begin
            assembling <= 0;
            gap <= 0;
            line_err <= 1;
        end
    end
endmodule
