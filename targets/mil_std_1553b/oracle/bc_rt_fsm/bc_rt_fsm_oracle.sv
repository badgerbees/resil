module bc_rt_fsm_oracle (
    input logic clk, rst_n, bc_mode, start,
    input logic [4:0] rt_address,
    input logic [15:0] command, payload,
    input logic addressed, supported,
    input logic rx_word_strobe, rx_data_kind, rx_good, status_sync_mid,
    input logic [4:0] rx_status_rt,
    input logic rx_message_error, tx_done, tx_parity_mid,
    output logic tx_request, tx_data_kind,
    output logic [15:0] tx_word,
    output logic [2:0] events
`ifdef FORMAL
    , output wire [3:0] proof_state
    , output wire [10:0] proof_age
`endif
);
    localparam IDLE=0, ISSUE_COMMAND=1, FINISH_COMMAND=2, ISSUE_DATA=3, SEND_PAYLOAD=4,
               STATUS_SYNC=5, STATUS_WORD=6, RECEIVE_PAYLOAD=7, STATUS_DELAY=8,
               ISSUE_STATUS=9, FINISH_STATUS=10;
    reg [3:0] phase;
    reg [10:0] elapsed;
`ifdef FORMAL
    assign proof_state = phase;
    assign proof_age = elapsed;
`endif
    assign tx_request = phase == ISSUE_COMMAND || phase == ISSUE_DATA || phase == ISSUE_STATUS;
    assign tx_data_kind = phase == ISSUE_DATA;
    assign tx_word = phase == ISSUE_COMMAND ? command : phase == ISSUE_DATA ? payload :
                     phase == ISSUE_STATUS ? {rt_address, 11'b0} : 16'b0;

    always @(posedge clk) begin
        events <= 0;
        if (!rst_n) begin
            phase <= IDLE;
            elapsed <= 0;
        end else begin
            if (phase == STATUS_SYNC || phase == STATUS_WORD || phase == RECEIVE_PAYLOAD || phase == STATUS_DELAY)
                elapsed <= elapsed + 1'b1;
            else elapsed <= 0;
            case (phase)
                IDLE: if (bc_mode) begin
                    if (start) phase <= ISSUE_COMMAND;
                end else if (addressed && rx_good && !rx_data_kind && rx_word_strobe) begin
                    if (supported) phase <= RECEIVE_PAYLOAD;
                    else events <= 3'b100;
                end
                ISSUE_COMMAND: phase <= FINISH_COMMAND;
                FINISH_COMMAND: if (tx_done) phase <= ISSUE_DATA;
                ISSUE_DATA: phase <= SEND_PAYLOAD;
                SEND_PAYLOAD: if (tx_parity_mid) phase <= STATUS_SYNC;
                STATUS_SYNC: if (status_sync_mid) begin phase <= STATUS_WORD; elapsed <= 0; end
                             else if (elapsed == 671) begin phase <= IDLE; events <= 3'b010; end
                STATUS_WORD: if (rx_word_strobe) begin
                    phase <= IDLE;
                    events <= (rx_data_kind || !rx_good || rx_status_rt != command[15:11] || rx_message_error)
                               ? 3'b100 : 3'b001;
                end else if (elapsed == 959) begin phase <= IDLE; events <= 3'b010; end
                RECEIVE_PAYLOAD: if (rx_word_strobe) begin
                    if (rx_data_kind && rx_good) begin phase <= STATUS_DELAY; elapsed <= 0; end
                    else begin phase <= IDLE; events <= 3'b100; end
                end else if (elapsed == 1151) begin phase <= IDLE; events <= 3'b100; end
                STATUS_DELAY: if (elapsed == 286) phase <= ISSUE_STATUS;
                ISSUE_STATUS: phase <= FINISH_STATUS;
                FINISH_STATUS: if (tx_done) begin phase <= IDLE; events <= 3'b001; end
                default: phase <= IDLE;
            endcase
        end
    end
endmodule
