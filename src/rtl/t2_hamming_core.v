// =============================================================================
// MyChip 2팀 - 직렬 해밍 거리 계산 core
//
//   cost[d] = popcount(L XOR R[d]),  d = 0..3
//   - 1의 개수를 세는 회로(popcount)는 1개만 두고 네 후보가 번갈아 사용
//   - 가장 작은 비용의 후보를 선택. 비용이 같으면 먼저 나온(작은 번호) 후보 유지
//   - tie_flag : "최종 최솟값"을 가진 후보가 둘 이상일 때만 1
//                (더 작은 비용이 나오면 다시 0으로 해제)
//
// 후보 하나를 처리하는 시간표 (후보 바이트를 받은 상승 에지 = t)
//   t        : diff_bits <= L XOR R[d]           (WAIT_BYTE  -> COUNT_BITS)
//   t+1..t+8 : diff_bits의 맨 아래 비트를 더함  (COUNT_BITS, 8번)
//   t+9      : 지금까지의 최솟값과 비교·갱신     (COMPARE    -> WAIT_BYTE)
// =============================================================================
`timescale 1ns/1ps
`default_nettype none

module t2_hamming_core (
    input  wire       clk,
    input  wire       reset,                   // 1이면 초기화 (동기식)

    // top(wrapper)에서 바이트를 넘겨받는 신호
    input  wire       candidate_valid,         // 1클록 동안 1: 이번 에지에서 바이트를 받음
    input  wire       candidate_is_reference,  // 1이면 기준값 L, 0이면 후보 R
    input  wire [1:0] candidate_index,         // 후보 번호 d (0~3)
    input  wire [7:0] candidate_byte,          // 바이트 값

    // top(wrapper)으로 돌려주는 신호
    output wire       comparing_now,           // 1이면 다음 에지에서 비교(COMPARE) 수행
    output wire [7:0] result_byte,             // 현재 저장된 결과 {tie,0,d,cost}
    output wire [7:0] result_byte_after_compare// 이번 비교가 끝나면 저장될 결과
);
    // ---------------- 상태 이름 ----------------
    localparam [1:0] ST_WAIT_BYTE  = 2'd0,   // 바이트 대기
                     ST_COUNT_BITS = 2'd1,   // 다른 비트 개수 세는 중 (8클록)
                     ST_COMPARE    = 2'd2;   // 최솟값과 비교 (1클록)

    localparam [3:0] INITIAL_BEST_COST = 4'd9;   // 어떤 비용(0~8)보다 큰 시작값

    reg [1:0] core_state;

    // ---------------- 계산용 레지스터 ----------------
    reg [7:0] reference_L;     // 기준값 L
    reg [7:0] diff_bits;       // L XOR R. 1인 자리가 "다른 자리". 매 클록 오른쪽으로 밀림
    reg [3:0] running_cost;    // 지금까지 센 1의 개수 (0~8)
    reg [2:0] bits_counted;    // 몇 번째 비트를 세고 있는지 (0~7)
    reg [1:0] current_index;   // 지금 세고 있는 후보 번호

    // ---------------- 지금까지의 1등 기록 ----------------
    reg [3:0] best_cost;
    reg [1:0] best_index;
    reg       tie_flag;

    // =========================================================================
    // 비교 로직 (조합 회로: 클록과 상관없이 항상 계산되어 있음)
    //   실제로 값을 저장하는 것은 아래 ST_COMPARE 상태에서 한 번
    // =========================================================================
    wire new_cost_is_smaller = (running_cost <  best_cost);
    wire new_cost_is_equal   = (running_cost == best_cost);

    // 더 작으면 새 값으로, 아니면 기존 값 유지 ("같으면 작은 번호 유지"가 여기서 결정됨)
    wire [3:0] best_cost_next  = new_cost_is_smaller ? running_cost  : best_cost;
    wire [1:0] best_index_next = new_cost_is_smaller ? current_index : best_index;

    wire tie_flag_next = new_cost_is_smaller ? 1'b0 :   // 더 작음 : 동률 해제
                         new_cost_is_equal   ? 1'b1 :   // 같음    : 동률
                                               tie_flag; // 더 큼   : 그대로

    // =========================================================================
    // 상태기계 (순차 회로: 상승 에지마다 한 번 실행)
    // =========================================================================
    always @(posedge clk) begin
        if (reset) begin
            core_state    <= ST_WAIT_BYTE;
            reference_L   <= 8'd0;
            diff_bits     <= 8'd0;
            running_cost  <= 4'd0;
            bits_counted  <= 3'd0;
            current_index <= 2'd0;
            best_cost     <= INITIAL_BEST_COST;
            best_index    <= 2'd0;
            tie_flag      <= 1'b0;
        end else begin
            case (core_state)

                // ---- 바이트 대기 ----
                ST_WAIT_BYTE: begin
                    if (candidate_valid) begin
                        if (candidate_is_reference) begin
                            // 새 작업의 시작(L): 이전 작업의 1등 기록을 지움
                            reference_L <= candidate_byte;
                            best_cost   <= INITIAL_BEST_COST;
                            best_index  <= 2'd0;
                            tie_flag    <= 1'b0;
                        end else begin
                            // 후보 R: L과 XOR 해서 "다른 자리"를 표시 (시점 t)
                            diff_bits     <= reference_L ^ candidate_byte;
                            running_cost  <= 4'd0;
                            bits_counted  <= 3'd0;
                            current_index <= candidate_index;
                            core_state    <= ST_COUNT_BITS;
                        end
                    end
                end

                // ---- 1의 개수 세기 (시점 t+1 ~ t+8) ----
                ST_COUNT_BITS: begin
                    // 맨 아래 비트가 1이면 +1  ({3'd0, 1비트} 로 4비트 폭을 맞춤)
                    running_cost <= running_cost + {3'd0, diff_bits[0]};
                    // 오른쪽으로 한 칸 밀어서 다음 비트를 맨 아래로
                    diff_bits    <= {1'b0, diff_bits[7:1]};
                    bits_counted <= bits_counted + 3'd1;
                    // 8번째 비트(7)를 더하는 에지에서 비교 단계로 이동
                    if (bits_counted == 3'd7)
                        core_state <= ST_COMPARE;
                end

                // ---- 최솟값과 비교 (시점 t+9) ----
                ST_COMPARE: begin
                    best_cost  <= best_cost_next;
                    best_index <= best_index_next;
                    tie_flag   <= tie_flag_next;
                    core_state <= ST_WAIT_BYTE;
                end

                default: core_state <= ST_WAIT_BYTE;
            endcase
        end
    end

    // ---------------- 출력 ----------------
    // 결과 바이트 형식: bit7=tie, bit6=0(예약), bit5:4=후보 번호, bit3:0=최소비용
    assign comparing_now             = (core_state == ST_COMPARE);
    assign result_byte               = {tie_flag,      1'b0, best_index,      best_cost};
    assign result_byte_after_compare = {tie_flag_next, 1'b0, best_index_next, best_cost_next};

endmodule

`default_nettype wire
