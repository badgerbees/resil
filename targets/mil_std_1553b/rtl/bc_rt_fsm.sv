module bc_rt_fsm (
    input  logic        clk, rst_n, bc_mode, start,
    input  logic [4:0]  rt_address,
    input  logic [15:0] command, payload,
    input  logic        addressed, supported,
    input  logic        rx_word_strobe, rx_data_kind, rx_good, status_sync_mid,
    input  logic [4:0]  rx_status_rt,
    input  logic        rx_message_error,
    input  logic        tx_done, tx_parity_mid,
    output logic        tx_request, tx_data_kind,
    output logic [15:0] tx_word,
    output logic [2:0]  events
`ifdef FORMAL
    , output wire [3:0] proof_state
    , output wire [10:0] proof_age
`endif
);
    typedef enum logic [3:0] {IDLE, SEND_CMD, CMD_BUSY, SEND_DATA, DATA_BUSY,
                             WAIT_SYNC, WAIT_STATUS, WAIT_DATA, RT_DELAY, SEND_STATUS, STATUS_BUSY} state_t;
    state_t state;
    logic [10:0] age;
`ifdef FORMAL
    assign proof_state = state;
    assign proof_age = age;
`endif
    localparam logic [10:0] STATUS_LAUNCH = 11'd286;
    localparam logic [10:0] BC_DEADLINE = 11'd671;
    localparam logic [10:0] WORD_DEADLINE = 11'd959;
    localparam logic [10:0] DATA_DEADLINE = 11'd1151;

    always_comb begin
        tx_word = '0;
        tx_request = 1'b0;
        tx_data_kind = 1'b0;
        case (state)
            SEND_CMD: begin tx_request = 1'b1; tx_word = command; end
            SEND_DATA: begin tx_request = 1'b1; tx_word = payload; tx_data_kind = 1'b1; end
            SEND_STATUS: begin tx_request = 1'b1; tx_word = {rt_address, 11'b0}; end
            default: begin end
        endcase
    end

    always_ff @(posedge clk) begin
        events <= 3'b0;
        if (!rst_n) begin
            state <= IDLE;
            age   <= '0;
        end else begin
            case (state)
                IDLE: begin
                    age <= '0;
                    if (bc_mode && start) state <= SEND_CMD;
                    else if (!bc_mode && rx_word_strobe && !rx_data_kind && rx_good && addressed) begin
                        if (supported) state <= WAIT_DATA;
                        else events[2] <= 1'b1;
                    end
                end
                SEND_CMD: state <= CMD_BUSY;
                CMD_BUSY: if (tx_done) state <= SEND_DATA;
                SEND_DATA: state <= DATA_BUSY;
                DATA_BUSY: if (tx_parity_mid) begin state <= WAIT_SYNC; age <= '0; end
                WAIT_SYNC: begin
                    if (status_sync_mid) begin state <= WAIT_STATUS; age <= '0; end
                    else if (age == BC_DEADLINE) begin state <= IDLE; events[1] <= 1'b1; end
                    else age <= age + 1'b1;
                end
                WAIT_STATUS: begin
                    if (rx_word_strobe) begin
                        state <= IDLE;
                        if (!rx_data_kind && rx_good && rx_status_rt == command[15:11] && !rx_message_error)
                            events[0] <= 1'b1;
                        else events[2] <= 1'b1;
                    end else if (age == WORD_DEADLINE) begin state <= IDLE; events[1] <= 1'b1; end
                    else age <= age + 1'b1;
                end
                WAIT_DATA: begin
                    if (rx_word_strobe) begin
                        age <= '0;
                        if (rx_data_kind && rx_good) state <= RT_DELAY;
                        else begin state <= IDLE; events[2] <= 1'b1; end
                    end else if (age == DATA_DEADLINE) begin state <= IDLE; events[2] <= 1'b1; end
                    else age <= age + 1'b1;
                end
                RT_DELAY: begin
                    if (age == STATUS_LAUNCH) state <= SEND_STATUS;
                    else age <= age + 1'b1;
                end
                SEND_STATUS: state <= STATUS_BUSY;
                STATUS_BUSY: if (tx_done) begin state <= IDLE; events[0] <= 1'b1; end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
