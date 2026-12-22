module csr_regfile (
    input  logic        clk, rst_n,
    input  logic        write_en,
    input  logic [2:0]  host_addr,
    input  logic [15:0] host_wdata,
    input  logic [2:0]  events,
    input  logic [15:0] rx_command,
    output logic [15:0] host_rdata,
    output logic [4:0]  rt_address,
    output logic        bc_mode, start,
    output logic [15:0] command, payload,
    output logic        addressed, supported
);
    logic [2:0] sticky;
    wire [2:0] clear = write_en && host_addr == 3 ? host_wdata[2:0] : 3'b0;
    assign start = write_en && host_addr == 4 && host_wdata[0];
    assign addressed = rx_command[15:11] == rt_address && rt_address != 31;
    assign supported = !rx_command[10] && rx_command[9:5] != 0 &&
                       rx_command[9:5] != 31 && rx_command[4:0] == 1;
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            rt_address <= '0;
            bc_mode    <= 1'b0;
            command    <= '0;
            payload    <= '0;
            sticky     <= '0;
        end else begin
            sticky <= (sticky & ~clear) | events;
            if (write_en) begin
                case (host_addr)
                    0: {bc_mode, rt_address} <= host_wdata[5:0];
                    1: command <= host_wdata;
                    2: payload <= host_wdata;
                    default: begin end
                endcase
            end
        end
    end
    always_comb begin
        case (host_addr)
            0: host_rdata = {10'b0, bc_mode, rt_address};
            1: host_rdata = command;
            2: host_rdata = payload;
            3: host_rdata = {13'b0, sticky};
            default: host_rdata = '0;
        endcase
    end
endmodule
