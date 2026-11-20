// =============================================================================
// MyChip 2팀 - 최상위(top) 모듈 / 외부 핀과 core를 잇는 wrapper
//
// 외부 핀 (논리 신호 13개, 이름은 문서 그대로)
//   CLK, RST_N, IN[3:0], IN_VALID, IN_READY, OUT[3:0], OUT_VALID
//
// 약속(프로토콜)
//   - 입력 5바이트 L, R0, R1, R2, R3. 각 바이트는 낮은 nibble 먼저 (A9 -> 9, A)
//   - 상승 에지 직전에 IN_VALID 와 IN_READY 가 모두 1일 때만 nibble 수신
//   - 계산 중(core로 전달, 비트 세기, 비교)과 출력 중에는 IN_READY = 0
//   - 결과 1바이트 {tie, 0, d[1:0], 최소비용[3:0]} 를 낮은 nibble부터 2클록 연속 출력
//   - reset 이후 첫 바이트가 L (START 신호나 명령 코드 없음)
//
// 입력이 쉬지 않고 들어올 때의 에지 번호 (계획서 4장 DISPATCH 안)
//   e0,e1 L 수신 / e2 L 전달 / e3~e14 R0 / e15~e26 R1 / e27~e38 R2
//   e39,e40 R3 수신 / e41 전달 / e42~e49 비트 세기 / e50 최종 비교
//   e51,e52 결과 nibble 출력 / e53 다음 작업 첫 nibble 수신 가능
//
// 출력 핀(IN_READY, OUT, OUT_VALID)은 모두 플립플롭에서 바로 나감 (순간 잡음 방지)
// =============================================================================
`timescale 1ns/1ps
`default_nettype none

module t2_top (
    input  wire       CLK,
    input  wire       RST_N,       // 0이면 초기화 (active-low)
    input  wire [3:0] IN,
    input  wire       IN_VALID,
    output wire       IN_READY,
    output wire [3:0] OUT,
    output wire       OUT_VALID
);
    // =========================================================================
    // reset 동기화: RST_N 을 플립플롭 2개에 통과시킨 뒤 사용
    //   RST_N 은 최소 4 상승 에지 동안 0 유지가 약속. 해제는 내부에 2클록 늦게 반영됨
    // =========================================================================
    reg [1:0] reset_sync_stages;
    always @(posedge CLK)
        reset_sync_stages <= {reset_sync_stages[0], RST_N};
    wire reset = ~reset_sync_stages[1];       // 내부에서는 1이면 초기화

    // =========================================================================
    // 상태 이름
    // =========================================================================
    localparam [2:0] ST_RECV_LOW     = 3'd0,   // 낮은 nibble 기다림
                     ST_RECV_HIGH    = 3'd1,   // 높은 nibble 기다림
                     ST_SEND_TO_CORE = 3'd2,   // 완성된 바이트를 core에 1클록 전달
                     ST_WAIT_CORE    = 3'd3,   // core가 비트 세기·비교를 끝낼 때까지 대기
                     ST_OUT_LOW      = 3'd4,   // 결과의 낮은 nibble 출력
                     ST_OUT_HIGH     = 3'd5;   // 결과의 높은 nibble 출력

    // 바이트 순서 번호: 0=L, 1=R0, 2=R1, 3=R2, 4=R3
    localparam [2:0] BYTE_INDEX_L          = 3'd0;
    // core에 전달한 직후 번호가 +1 되므로, 대기 중에 5이면 R3까지 전달이 끝난 것
    localparam [2:0] BYTE_INDEX_AFTER_LAST = 3'd5;

    reg [2:0] state, next_state;

    // ---------------- 입력 조립 ----------------
    reg [3:0] low_nibble;        // 먼저 받은 낮은 nibble 보관
    reg [7:0] assembled_byte;    // 두 nibble을 합친 바이트
    reg [2:0] byte_index;        // 지금 몇 번째 바이트인지

    // ---------------- 출력 핀용 레지스터 ----------------
    reg       in_ready_reg;
    reg       out_valid_reg;
    reg [3:0] out_nibble_reg;

    // 이번 상승 에지에서 nibble 하나를 실제로 받는가?
    wire nibble_accepted = IN_VALID & in_ready_reg;

    // =========================================================================
    // core 연결
    // =========================================================================
    wire       core_comparing_now;
    /* verilator lint_off UNUSEDSIGNAL */   // 출력 nibble마다 8비트 중 절반만 사용
    wire [7:0] core_result_byte;
    wire [7:0] core_result_after_compare;
    /* verilator lint_on UNUSEDSIGNAL */

    wire send_byte_to_core = (state == ST_SEND_TO_CORE);   // 이 상태에서 딱 1클록

    t2_hamming_core u_core (
        .clk                       (CLK),
        .reset                     (reset),
        .candidate_valid           (send_byte_to_core),
        .candidate_is_reference    (byte_index == BYTE_INDEX_L),
        .candidate_index           (byte_index[1:0] - 2'd1),   // 바이트 1~4 -> 후보 번호 0~3
        .candidate_byte            (assembled_byte),
        .comparing_now             (core_comparing_now),
        .result_byte               (core_result_byte),
        .result_byte_after_compare (core_result_after_compare)
    );

    // =========================================================================
    // ① 다음 상태 계산 (조합 회로: 저장하지 않고 계산만)
    // =========================================================================
    always @(*) begin
        next_state = state;    // 기본값: 그대로 (빠뜨린 경우에도 latch가 생기지 않게)
        case (state)
            ST_RECV_LOW:
                if (nibble_accepted) next_state = ST_RECV_HIGH;

            ST_RECV_HIGH:
                if (nibble_accepted) next_state = ST_SEND_TO_CORE;

            ST_SEND_TO_CORE:
                // L은 계산할 것이 없으므로 바로 다음 바이트를 받으러 감
                next_state = (byte_index == BYTE_INDEX_L) ? ST_RECV_LOW : ST_WAIT_CORE;

            ST_WAIT_CORE:
                if (core_comparing_now)   // core가 이번 에지에서 비교를 끝냄
                    next_state = (byte_index == BYTE_INDEX_AFTER_LAST) ? ST_OUT_LOW   // R3까지 끝: 출력
                                                                       : ST_RECV_LOW; // 다음 후보 받기
            ST_OUT_LOW:  next_state = ST_OUT_HIGH;
            ST_OUT_HIGH: next_state = ST_RECV_LOW;
            default:     next_state = ST_RECV_LOW;
        endcase
    end

    // =========================================================================
    // ② 저장 (순차 회로: 상승 에지마다)
    // =========================================================================
    always @(posedge CLK) begin
        if (reset) begin
            state          <= ST_RECV_LOW;
            low_nibble     <= 4'd0;
            assembled_byte <= 8'd0;
            byte_index     <= BYTE_INDEX_L;
            in_ready_reg   <= 1'b0;     // reset 중에는 입력을 받지 않음
            out_valid_reg  <= 1'b0;
            out_nibble_reg <= 4'd0;
        end else begin
            state <= next_state;

            // 입력 조립: 낮은 nibble을 보관했다가, 높은 nibble을 위쪽에 붙임
            if (state == ST_RECV_LOW  && nibble_accepted) low_nibble     <= IN;
            if (state == ST_RECV_HIGH && nibble_accepted) assembled_byte <= {IN, low_nibble};

            // 바이트 번호: core에 전달한 직후 +1, 결과 출력이 끝나면 다시 L(0)부터
            if (state == ST_SEND_TO_CORE)  byte_index <= byte_index + 3'd1;
            else if (state == ST_OUT_HIGH) byte_index <= BYTE_INDEX_L;

            // 출력 핀: 레지스터는 한 클록 늦게 바뀌므로 "다음 상태"를 보고 미리 세팅
            in_ready_reg  <= (next_state == ST_RECV_LOW) || (next_state == ST_RECV_HIGH);
            out_valid_reg <= (next_state == ST_OUT_LOW)  || (next_state == ST_OUT_HIGH);

            if (next_state == ST_OUT_LOW)
                // 이 에지에서 core가 마지막 비교를 저장하므로, 저장될 값을 미리 가져옴
                out_nibble_reg <= core_result_after_compare[3:0];
            else if (next_state == ST_OUT_HIGH)
                // 이때는 core에 최종 결과가 이미 저장되어 있음
                out_nibble_reg <= core_result_byte[7:4];
            else
                out_nibble_reg <= 4'd0;
        end
    end

    assign IN_READY  = in_ready_reg;
    assign OUT_VALID = out_valid_reg;
    assign OUT       = out_nibble_reg;

endmodule

`default_nettype wire
