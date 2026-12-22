module z80_decoder (
    input logic clk, rst_n,
    input logic [7:0] opcode,
    output logic [2:0] kind, dst_sel, src_sel, alu_op,
    output logic [1:0] length
);
    wire [2:0] field = opcode[5:3];
    wire [2:0] low = opcode[2:0];

    always_ff @(posedge clk) begin
        {kind, length, dst_sel, src_sel, alu_op} <= '0;
        if (rst_n) begin
            case (opcode[7:6])
                2'b00: begin
                    if (opcode == 8'h00) begin
                        kind <= 1;
                        length <= 1;
                    end else if (low == 6 && field != 6) begin
                        kind <= 3;
                        length <= 2;
                        dst_sel <= field;
                    end
                end
                2'b01: if (field != 6 && low != 6) begin
                    kind <= 2;
                    length <= 1;
                    dst_sel <= field;
                    src_sel <= low;
                end
                2'b10: if (field != 1 && field != 3 && low != 6) begin
                    kind <= 4;
                    length <= 1;
                    dst_sel <= 7;
                    src_sel <= low;
                    alu_op <= field;
                end
                2'b11: if (opcode == 8'hc3) begin
                    kind <= 5;
                    length <= 3;
                end
            endcase
        end
    end
endmodule
