module z80_regs (
    input logic clk, rst_n, write_en,
    input logic [2:0] write_sel, read_sel,
    input logic [7:0] write_data,
    input logic [1:0] pair_sel,
    output logic [7:0] read_data,
    output logic [15:0] pair_data,
    output logic [7:0] accumulator, flags
);
    logic [7:0] bank [0:7];

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            for (int index = 0; index < 8; index++) bank[index] <= 0;
        end else if (write_en) bank[write_sel] <= write_data;
    end

    assign read_data = bank[read_sel];
    assign accumulator = bank[7];
    assign flags = bank[6];

    always_comb begin
        case (pair_sel)
            2'd0: pair_data = {bank[0], bank[1]};
            2'd1: pair_data = {bank[2], bank[3]};
            2'd2: pair_data = {bank[4], bank[5]};
            default: pair_data = 0;
        endcase
    end
endmodule
