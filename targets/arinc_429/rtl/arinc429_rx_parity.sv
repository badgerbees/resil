module arinc429_rx_parity (
    input  logic        clk, rst_n, rx_hi, rx_lo,
    output logic        word_valid,
    output logic [31:0] word_data,
    output logic        parity_err, line_err
`ifdef FORMAL
    , output wire [16:0] witness_progress
    , output wire [31:0] witness_word
`endif
);
    logic receiving, polarity;
    logic [5:0] quiet;
    logic [3:0] tick;
    logic [4:0] index;
    logic [31:0] collected;
    wire active = rx_hi ^ rx_lo;
    wire is_null = !(rx_hi || rx_lo);
    wire [4:0] address = index < 8 ? 5'd7 - index : index;
    wire broken = (tick == 0 && !active) ||
                  (tick >= 1 && tick < 5 && (!active || rx_hi != polarity)) ||
                  (tick >= 5 && !is_null);
`ifdef FORMAL
    assign witness_progress = {receiving, receiving ? 6'b0 : quiet, receiving ? tick : 4'b0,
                               receiving ? index : 5'b0, receiving && polarity};
    assign witness_word = receiving ? collected : 32'b0;
`endif
    always_ff @(posedge clk) begin
        word_valid <= 0;
        parity_err <= 0;
        line_err   <= 0;
        if (!rst_n) begin
            word_data <= 0;
            receiving <= 0;
            polarity  <= 0;
            quiet     <= 40;
            tick      <= 0;
            index     <= 0;
            collected <= 0;
        end else if (receiving) begin
            if (broken) begin
                receiving <= 0;
                quiet <= 0;
                line_err <= 1;
            end else if (tick == 9) begin
                tick <= 0;
                if (index == 31) begin
                    receiving <= 0;
                    quiet <= 0;
                    word_valid <= ^collected;
                    parity_err <= ~^collected;
                    if (^collected) word_data <= collected;
                end else index <= index + 1'b1;
            end else begin
                tick <= tick + 1'b1;
                if (tick == 0) begin
                    collected[address] <= rx_hi;
                    polarity <= rx_hi;
                end
            end
        end else if (is_null) begin
            if (quiet < 40) quiet <= quiet + 1'b1;
        end else if (active && quiet == 40) begin
            receiving <= 1;
            tick <= 1;
            index <= 0;
            collected <= {24'b0, rx_hi, 7'b0};
            polarity <= rx_hi;
        end else begin
            quiet <= 0;
            line_err <= 1;
        end
    end
endmodule
