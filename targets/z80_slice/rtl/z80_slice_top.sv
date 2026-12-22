module z80_slice_top (
    input logic clk, rst_n,
    input logic [7:0] opcode, next_byte, following_byte,
    output logic [15:0] pc,
    output logic [7:0] accumulator, flags,
    output logic retired, illegal
);
    localparam logic [2:0] NOP = 1, LD_REG = 2, LD_IMM = 3, ALU = 4, JP = 5;
    typedef enum logic [1:0] {FETCH, EXECUTE, WRITE_RESULT, WRITE_FLAGS} phase_t;
    phase_t phase;
    logic [2:0] kind, dst_sel, src_sel, alu_op, write_sel;
    logic [1:0] length;
    logic [7:0] read_data, alu_result, alu_flags, pending_flags, write_data;
    logic [15:0] unused_pair;
    logic write_en;

    z80_decoder decode(.clk, .rst_n, .opcode, .kind, .length, .dst_sel, .src_sel, .alu_op);
    z80_regs register_bank(.clk, .rst_n, .write_en, .write_sel, .write_data,
                           .read_sel(src_sel), .pair_sel(2'd0), .read_data,
                           .pair_data(unused_pair), .accumulator, .flags);
    z80_alu execute_alu(.clk, .rst_n, .op(alu_op), .lhs(accumulator), .rhs(read_data),
                        .carry_in(flags[0]), .result(alu_result), .flags(alu_flags));

    always_comb begin
        write_en = 0;
        write_sel = dst_sel;
        write_data = 0;
        case (phase)
            EXECUTE: begin
                write_en = kind == LD_REG || kind == LD_IMM;
                write_data = kind == LD_IMM ? next_byte : read_data;
            end
            WRITE_RESULT: begin
                write_en = alu_op != 7;
                write_sel = 7;
                write_data = alu_result;
            end
            WRITE_FLAGS: begin
                write_en = 1;
                write_sel = 6;
                write_data = pending_flags;
            end
            default: begin end
        endcase
    end

    always_ff @(posedge clk) begin
        retired <= 0;
        if (!rst_n) begin
            pc <= 0;
            phase <= FETCH;
            illegal <= 0;
            pending_flags <= 0;
        end else if (!illegal) begin
            case (phase)
                FETCH: phase <= EXECUTE;
                EXECUTE: begin
                    case (kind)
                        NOP, LD_REG, LD_IMM, JP: begin
                            pc <= kind == JP ? {following_byte, next_byte} : pc + {14'b0, length};
                            retired <= 1;
                            phase <= FETCH;
                        end
                        ALU: phase <= WRITE_RESULT;
                        default: illegal <= 1;
                    endcase
                end
                WRITE_RESULT: begin
                    pending_flags <= alu_flags;
                    phase <= WRITE_FLAGS;
                end
                WRITE_FLAGS: begin
                    pc <= pc + {14'b0, length};
                    retired <= 1;
                    phase <= FETCH;
                end
            endcase
        end
    end
endmodule
