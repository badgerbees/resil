module z80_alu (
    input logic clk, rst_n,
    input logic [2:0] op,
    input logic [7:0] lhs, rhs,
    input logic carry_in,
    output logic [7:0] result, flags
);
    logic [8:0] extended;
    logic [4:0] half_lhs, half_rhs;
    logic [7:0] value;
    logic sub, carry, half, pv;

    always_comb begin
        sub = op == 3'd2 || op == 3'd3 || op == 3'd7;
        carry = carry_in && (op == 3'd1 || op == 3'd3);
        half_lhs = {1'b0, lhs[3:0]};
        half_rhs = {1'b0, rhs[3:0]} + {4'b0, carry};
        if (sub) begin
            extended = {1'b0, lhs} - {1'b0, rhs} - {8'b0, carry};
            half = half_lhs < half_rhs;
        end else begin
            extended = {1'b0, lhs} + {1'b0, rhs} + {8'b0, carry};
            half = half_lhs + half_rhs > 5'd15;
        end
        case (op)
            3'd4: value = lhs & rhs;
            3'd5: value = lhs ^ rhs;
            3'd6: value = lhs | rhs;
            default: value = extended[7:0];
        endcase
        if (op >= 3'd4 && op <= 3'd6) begin
            carry = 0;
            half = op == 3'd4;
            pv = ~^value;
        end else begin
            carry = extended[8];
            pv = (lhs[7] ^ value[7]) && ((lhs[7] ^ rhs[7]) == sub);
        end
    end

    always_ff @(posedge clk) begin
        result <= rst_n ? value : 8'b0;
        flags <= rst_n ? {value[7], value == 0, 1'b0, half, 1'b0, pv, sub, carry} : 8'b0;
    end
endmodule
