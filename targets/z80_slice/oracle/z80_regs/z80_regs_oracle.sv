module z80_regs_oracle (
    input logic clk, rst_n, write_en,
    input logic [2:0] write_sel, read_sel,
    input logic [7:0] write_data,
    input logic [1:0] pair_sel,
    output logic [7:0] read_data,
    output logic [15:0] pair_data,
    output logic [7:0] accumulator, flags
);
    logic [63:0] bytes;
    for (genvar i = 0; i < 8; i = i + 1) begin : storage
        always @(posedge clk)
            if (!rst_n) bytes[8*i +: 8] <= 0;
            else if (write_en && write_sel == 3'(i)) bytes[8*i +: 8] <= write_data;
    end

    assign read_data = bytes[{read_sel, 3'b0} +: 8];
    wire [15:0] selected = bytes[{pair_sel, 4'b0} +: 16];
    assign pair_data = pair_sel == 3 ? 16'b0 : {selected[7:0], selected[15:8]};
    assign {accumulator, flags} = bytes[63:48];
endmodule
