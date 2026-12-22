module z80_alu_oracle (
    input logic clk, rst_n,
    input logic [2:0] op,
    input logic [7:0] lhs, rhs,
    input logic carry_in,
    output logic [7:0] result, flags
);
    integer a, b, ci, signed_total, unsigned_total, low_total;
    logic [7:0] answer;
    logic arithmetic, minus, half, overflow, carry;

    always_comb begin
        a = $signed({{24{lhs[7]}}, lhs});
        b = $signed({{24{rhs[7]}}, rhs});
        ci = (op == 1 || op == 3) && carry_in ? 1 : 0;
        arithmetic = op < 4 || op == 7;
        minus = op == 2 || op == 3 || op == 7;
        signed_total = minus ? a - b - ci : a + b + ci;
        unsigned_total = minus ? {24'b0, lhs} - {24'b0, rhs} - ci : {24'b0, lhs} + {24'b0, rhs} + ci;
        low_total = minus ? {28'b0, lhs[3:0]} - {28'b0, rhs[3:0]} - ci :
                            {28'b0, lhs[3:0]} + {28'b0, rhs[3:0]} + ci;
        case (op)
            4: answer = lhs & rhs;
            5: answer = lhs ^ rhs;
            6: answer = lhs | rhs;
            default: answer = unsigned_total[7:0];
        endcase
        half = arithmetic ? low_total < 0 || low_total > 15 : op == 4;
        overflow = arithmetic ? signed_total < -128 || signed_total > 127 : ~^answer;
        carry = arithmetic && (unsigned_total < 0 || unsigned_total > 255);
    end

    always @(posedge clk)
        if (!rst_n) {result, flags} <= 0;
        else begin
            result <= answer;
            flags <= {answer[7], answer == 0, 1'b0, half, 1'b0, overflow, minus, carry};
        end
endmodule
