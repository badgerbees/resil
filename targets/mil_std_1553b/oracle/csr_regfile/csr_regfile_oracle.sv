module csr_regfile_oracle (
    input logic clk, rst_n, write_en,
    input logic [2:0] host_addr,
    input logic [15:0] host_wdata,
    input logic [2:0] events,
    input logic [15:0] rx_command,
    output logic [15:0] host_rdata,
    output logic [4:0] rt_address,
    output logic bc_mode, start,
    output logic [15:0] command, payload,
    output logic addressed, supported
);
    reg [5:0] cfg;
    reg [2:0] status;
    assign rt_address = cfg[4:0];
    assign bc_mode = cfg[5];
    assign start = host_wdata[0] & (host_addr == 4) & write_en;
    assign addressed = (rx_command[15:11] != 31) & (rx_command[15:11] == cfg[4:0]);
    always_comb begin
        casez (rx_command[10:0])
            11'b0_?????_00001: supported = rx_command[9:5] > 0 && rx_command[9:5] < 31;
            default: supported = 0;
        endcase
        host_rdata = '0;
        if (host_addr == 0) host_rdata[5:0] = cfg;
        if (host_addr == 1) host_rdata = command;
        if (host_addr == 2) host_rdata = payload;
        if (host_addr == 3) host_rdata[2:0] = status;
    end
    integer bit_index;
    always @(posedge clk) begin
        if (!rst_n) begin
            cfg <= 0;
            status <= 0;
            command <= 0;
            payload <= 0;
        end else begin
            for (bit_index = 0; bit_index < 3; bit_index = bit_index + 1) begin
                if (events[bit_index]) status[bit_index] <= 1;
                else if (write_en && host_addr == 3 && host_wdata[bit_index]) status[bit_index] <= 0;
            end
            if (write_en && host_addr == 0) cfg <= host_wdata[5:0];
            if (write_en && host_addr == 1) command <= host_wdata;
            if (write_en && host_addr == 2) payload <= host_wdata;
        end
    end
endmodule
