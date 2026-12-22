module z80_decoder_oracle (
    input logic clk, rst_n,
    input logic [7:0] opcode,
    output logic [2:0] kind, dst_sel, src_sel, alu_op,
    output logic [1:0] length
);
    logic [13:0] micro_op;
    // Fixed opcode map, with control fields in kind, length, dst, src, ALU order.
    always_comb begin
        case (opcode)
            8'h00: micro_op = {3'd1, 2'd1, 3'd0, 3'd0, 3'd0};
            8'h06: micro_op = {3'd3, 2'd2, 3'd0, 3'd0, 3'd0};
            8'h0e: micro_op = {3'd3, 2'd2, 3'd1, 3'd0, 3'd0};
            8'h16: micro_op = {3'd3, 2'd2, 3'd2, 3'd0, 3'd0};
            8'h1e: micro_op = {3'd3, 2'd2, 3'd3, 3'd0, 3'd0};
            8'h26: micro_op = {3'd3, 2'd2, 3'd4, 3'd0, 3'd0};
            8'h2e: micro_op = {3'd3, 2'd2, 3'd5, 3'd0, 3'd0};
            8'h3e: micro_op = {3'd3, 2'd2, 3'd7, 3'd0, 3'd0};
            8'h40: micro_op = {3'd2, 2'd1, 3'd0, 3'd0, 3'd0};
            8'h41: micro_op = {3'd2, 2'd1, 3'd0, 3'd1, 3'd0};
            8'h42: micro_op = {3'd2, 2'd1, 3'd0, 3'd2, 3'd0};
            8'h43: micro_op = {3'd2, 2'd1, 3'd0, 3'd3, 3'd0};
            8'h44: micro_op = {3'd2, 2'd1, 3'd0, 3'd4, 3'd0};
            8'h45: micro_op = {3'd2, 2'd1, 3'd0, 3'd5, 3'd0};
            8'h47: micro_op = {3'd2, 2'd1, 3'd0, 3'd7, 3'd0};
            8'h48: micro_op = {3'd2, 2'd1, 3'd1, 3'd0, 3'd0};
            8'h49: micro_op = {3'd2, 2'd1, 3'd1, 3'd1, 3'd0};
            8'h4a: micro_op = {3'd2, 2'd1, 3'd1, 3'd2, 3'd0};
            8'h4b: micro_op = {3'd2, 2'd1, 3'd1, 3'd3, 3'd0};
            8'h4c: micro_op = {3'd2, 2'd1, 3'd1, 3'd4, 3'd0};
            8'h4d: micro_op = {3'd2, 2'd1, 3'd1, 3'd5, 3'd0};
            8'h4f: micro_op = {3'd2, 2'd1, 3'd1, 3'd7, 3'd0};
            8'h50: micro_op = {3'd2, 2'd1, 3'd2, 3'd0, 3'd0};
            8'h51: micro_op = {3'd2, 2'd1, 3'd2, 3'd1, 3'd0};
            8'h52: micro_op = {3'd2, 2'd1, 3'd2, 3'd2, 3'd0};
            8'h53: micro_op = {3'd2, 2'd1, 3'd2, 3'd3, 3'd0};
            8'h54: micro_op = {3'd2, 2'd1, 3'd2, 3'd4, 3'd0};
            8'h55: micro_op = {3'd2, 2'd1, 3'd2, 3'd5, 3'd0};
            8'h57: micro_op = {3'd2, 2'd1, 3'd2, 3'd7, 3'd0};
            8'h58: micro_op = {3'd2, 2'd1, 3'd3, 3'd0, 3'd0};
            8'h59: micro_op = {3'd2, 2'd1, 3'd3, 3'd1, 3'd0};
            8'h5a: micro_op = {3'd2, 2'd1, 3'd3, 3'd2, 3'd0};
            8'h5b: micro_op = {3'd2, 2'd1, 3'd3, 3'd3, 3'd0};
            8'h5c: micro_op = {3'd2, 2'd1, 3'd3, 3'd4, 3'd0};
            8'h5d: micro_op = {3'd2, 2'd1, 3'd3, 3'd5, 3'd0};
            8'h5f: micro_op = {3'd2, 2'd1, 3'd3, 3'd7, 3'd0};
            8'h60: micro_op = {3'd2, 2'd1, 3'd4, 3'd0, 3'd0};
            8'h61: micro_op = {3'd2, 2'd1, 3'd4, 3'd1, 3'd0};
            8'h62: micro_op = {3'd2, 2'd1, 3'd4, 3'd2, 3'd0};
            8'h63: micro_op = {3'd2, 2'd1, 3'd4, 3'd3, 3'd0};
            8'h64: micro_op = {3'd2, 2'd1, 3'd4, 3'd4, 3'd0};
            8'h65: micro_op = {3'd2, 2'd1, 3'd4, 3'd5, 3'd0};
            8'h67: micro_op = {3'd2, 2'd1, 3'd4, 3'd7, 3'd0};
            8'h68: micro_op = {3'd2, 2'd1, 3'd5, 3'd0, 3'd0};
            8'h69: micro_op = {3'd2, 2'd1, 3'd5, 3'd1, 3'd0};
            8'h6a: micro_op = {3'd2, 2'd1, 3'd5, 3'd2, 3'd0};
            8'h6b: micro_op = {3'd2, 2'd1, 3'd5, 3'd3, 3'd0};
            8'h6c: micro_op = {3'd2, 2'd1, 3'd5, 3'd4, 3'd0};
            8'h6d: micro_op = {3'd2, 2'd1, 3'd5, 3'd5, 3'd0};
            8'h6f: micro_op = {3'd2, 2'd1, 3'd5, 3'd7, 3'd0};
            8'h78: micro_op = {3'd2, 2'd1, 3'd7, 3'd0, 3'd0};
            8'h79: micro_op = {3'd2, 2'd1, 3'd7, 3'd1, 3'd0};
            8'h7a: micro_op = {3'd2, 2'd1, 3'd7, 3'd2, 3'd0};
            8'h7b: micro_op = {3'd2, 2'd1, 3'd7, 3'd3, 3'd0};
            8'h7c: micro_op = {3'd2, 2'd1, 3'd7, 3'd4, 3'd0};
            8'h7d: micro_op = {3'd2, 2'd1, 3'd7, 3'd5, 3'd0};
            8'h7f: micro_op = {3'd2, 2'd1, 3'd7, 3'd7, 3'd0};
            8'h80: micro_op = {3'd4, 2'd1, 3'd7, 3'd0, 3'd0};
            8'h81: micro_op = {3'd4, 2'd1, 3'd7, 3'd1, 3'd0};
            8'h82: micro_op = {3'd4, 2'd1, 3'd7, 3'd2, 3'd0};
            8'h83: micro_op = {3'd4, 2'd1, 3'd7, 3'd3, 3'd0};
            8'h84: micro_op = {3'd4, 2'd1, 3'd7, 3'd4, 3'd0};
            8'h85: micro_op = {3'd4, 2'd1, 3'd7, 3'd5, 3'd0};
            8'h87: micro_op = {3'd4, 2'd1, 3'd7, 3'd7, 3'd0};
            8'h90: micro_op = {3'd4, 2'd1, 3'd7, 3'd0, 3'd2};
            8'h91: micro_op = {3'd4, 2'd1, 3'd7, 3'd1, 3'd2};
            8'h92: micro_op = {3'd4, 2'd1, 3'd7, 3'd2, 3'd2};
            8'h93: micro_op = {3'd4, 2'd1, 3'd7, 3'd3, 3'd2};
            8'h94: micro_op = {3'd4, 2'd1, 3'd7, 3'd4, 3'd2};
            8'h95: micro_op = {3'd4, 2'd1, 3'd7, 3'd5, 3'd2};
            8'h97: micro_op = {3'd4, 2'd1, 3'd7, 3'd7, 3'd2};
            8'ha0: micro_op = {3'd4, 2'd1, 3'd7, 3'd0, 3'd4};
            8'ha1: micro_op = {3'd4, 2'd1, 3'd7, 3'd1, 3'd4};
            8'ha2: micro_op = {3'd4, 2'd1, 3'd7, 3'd2, 3'd4};
            8'ha3: micro_op = {3'd4, 2'd1, 3'd7, 3'd3, 3'd4};
            8'ha4: micro_op = {3'd4, 2'd1, 3'd7, 3'd4, 3'd4};
            8'ha5: micro_op = {3'd4, 2'd1, 3'd7, 3'd5, 3'd4};
            8'ha7: micro_op = {3'd4, 2'd1, 3'd7, 3'd7, 3'd4};
            8'ha8: micro_op = {3'd4, 2'd1, 3'd7, 3'd0, 3'd5};
            8'ha9: micro_op = {3'd4, 2'd1, 3'd7, 3'd1, 3'd5};
            8'haa: micro_op = {3'd4, 2'd1, 3'd7, 3'd2, 3'd5};
            8'hab: micro_op = {3'd4, 2'd1, 3'd7, 3'd3, 3'd5};
            8'hac: micro_op = {3'd4, 2'd1, 3'd7, 3'd4, 3'd5};
            8'had: micro_op = {3'd4, 2'd1, 3'd7, 3'd5, 3'd5};
            8'haf: micro_op = {3'd4, 2'd1, 3'd7, 3'd7, 3'd5};
            8'hb0: micro_op = {3'd4, 2'd1, 3'd7, 3'd0, 3'd6};
            8'hb1: micro_op = {3'd4, 2'd1, 3'd7, 3'd1, 3'd6};
            8'hb2: micro_op = {3'd4, 2'd1, 3'd7, 3'd2, 3'd6};
            8'hb3: micro_op = {3'd4, 2'd1, 3'd7, 3'd3, 3'd6};
            8'hb4: micro_op = {3'd4, 2'd1, 3'd7, 3'd4, 3'd6};
            8'hb5: micro_op = {3'd4, 2'd1, 3'd7, 3'd5, 3'd6};
            8'hb7: micro_op = {3'd4, 2'd1, 3'd7, 3'd7, 3'd6};
            8'hb8: micro_op = {3'd4, 2'd1, 3'd7, 3'd0, 3'd7};
            8'hb9: micro_op = {3'd4, 2'd1, 3'd7, 3'd1, 3'd7};
            8'hba: micro_op = {3'd4, 2'd1, 3'd7, 3'd2, 3'd7};
            8'hbb: micro_op = {3'd4, 2'd1, 3'd7, 3'd3, 3'd7};
            8'hbc: micro_op = {3'd4, 2'd1, 3'd7, 3'd4, 3'd7};
            8'hbd: micro_op = {3'd4, 2'd1, 3'd7, 3'd5, 3'd7};
            8'hbf: micro_op = {3'd4, 2'd1, 3'd7, 3'd7, 3'd7};
            8'hc3: micro_op = {3'd5, 2'd3, 3'd0, 3'd0, 3'd0};
            default: micro_op = 0;
        endcase
    end
    always @(posedge clk)
        {kind, length, dst_sel, src_sel, alu_op} <= rst_n ? micro_op : 14'b0;
endmodule
