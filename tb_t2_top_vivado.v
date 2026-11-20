// =============================================================================
// tb_t2_top_vivado : Vivado(xsim) 기본 설정으로 바로 도는 Verilog-2001 버전
//   - SystemVerilog 문법 없음 (fork/join_any, disable fork, $urandom 제거)
//   - +quick 같은 실행 옵션 대신 아래 parameter RUN_FULL_PAIRS 로 조절
//   - 출력 메시지는 Vivado 콘솔에서 깨지지 않도록 영어
//   - Vivado 기본 실행 시간은 1000ns 이므로, 시뮬레이션 시작 후 Run All(▶|) 을 누를 것
//
// 구성
//   [가짜 호스트] send_job(L,R0..R3) --> IN 핀 --> [DUT: t2_top]
//        |                                              |
//        +--> [정답 모델] reference_model --> 기대값 줄  |
//                                              |        v
//                         [모니터] OUT 핀 관찰 --> 기대값과 비교 --> error_count
//
//   - 호스트는 하강 에지에서 값을 바꾸고, DUT와 모니터는 상승 에지에서 읽음
//   - 정답 모델은 RTL과 다른 방식(네 비용을 모두 구한 뒤 최솟값·개수 세기)
//
// 시험 항목: 지연 시간 / 경계 9종 / 비용 조합 6,561 / L·R 65,536쌍 /
//            무작위 10,000작업 / reset 복구 56지점
// Icarus에서도 실행 가능: iverilog -g2001 -o tb.vvp tb_t2_top_vivado.v t2_hamming_core.v t2_top.v
// =============================================================================
`timescale 1ns/1ps
`default_nettype none

module tb_t2_top_vivado;
    // 1로 바꾸면 L/R 65,536쌍 전수검사까지 실행 (xsim에서는 수 분 이상 걸릴 수 있음)
    parameter RUN_FULL_PAIRS = 0;

    // =========================================================================
    // DUT(시험 대상)와 클록
    // =========================================================================
    reg        CLK      = 0;     // TB가 직접 구동하는 신호는 reg
    reg        RST_N    = 0;
    reg  [3:0] IN       = 0;
    reg        IN_VALID = 0;
    wire       IN_READY;         // DUT가 구동하는 신호는 wire
    wire [3:0] OUT;
    wire       OUT_VALID;

    t2_top dut (.CLK(CLK), .RST_N(RST_N), .IN(IN), .IN_VALID(IN_VALID),
                .IN_READY(IN_READY), .OUT(OUT), .OUT_VALID(OUT_VALID));

    always #50 CLK = ~CLK;       // 50ns마다 반전 -> 주기 100ns = 10 MHz

    // =========================================================================
    // 정답 모델 (RTL과 다른 방식으로 작성)
    // =========================================================================
    function [3:0] popcount8(input [7:0] value);
        integer bit_pos;
        begin
            popcount8 = 0;
            for (bit_pos = 0; bit_pos < 8; bit_pos = bit_pos + 1)
                popcount8 = popcount8 + value[bit_pos];
        end
    endfunction

    function [7:0] reference_model(input [7:0] L,  input [7:0] R0, input [7:0] R1,
                                   input [7:0] R2, input [7:0] R3);
        reg [3:0] cost0, cost1, cost2, cost3;
        reg [3:0] min_cost;
        reg [1:0] winner_index;
        integer   num_at_min;
        begin
            // 1) 네 후보의 비용을 모두 계산
            cost0 = popcount8(L ^ R0);  cost1 = popcount8(L ^ R1);
            cost2 = popcount8(L ^ R2);  cost3 = popcount8(L ^ R3);

            // 2) 최솟값 찾기: 뒤(d=3)에서 앞(d=0)으로 가며 "<=" 비교
            //    -> 같은 값이면 앞쪽(작은 번호)이 마지막에 덮어써서 선택됨
            min_cost = 15;  winner_index = 0;
            if (cost3 <= min_cost) begin min_cost = cost3; winner_index = 3; end
            if (cost2 <= min_cost) begin min_cost = cost2; winner_index = 2; end
            if (cost1 <= min_cost) begin min_cost = cost1; winner_index = 1; end
            if (cost0 <= min_cost) begin min_cost = cost0; winner_index = 0; end

            // 3) 최솟값을 가진 후보가 몇 개인지 세서 tie 결정
            num_at_min = (cost0 == min_cost) + (cost1 == min_cost)
                       + (cost2 == min_cost) + (cost3 == min_cost);

            reference_model = {(num_at_min > 1), 1'b0, winner_index, min_cost};
        end
    endfunction

    // =========================================================================
    // 기대값 줄 (보낸 순서대로 결과가 나와야 함)
    // =========================================================================
    reg [7:0] expected_queue [0:1023];
    integer   expected_write_pos = 0;   // 다음에 기대값을 넣을 위치
    integer   expected_read_pos  = 0;   // 다음에 비교할 기대값 위치
    integer   error_count   = 0;
    integer   results_checked = 0;

    // =========================================================================
    // 모니터: 상승 에지마다 핀을 관찰 (에지 직전의 값을 읽음)
    // =========================================================================
    integer   cycle_count            = 0;
    integer   inputs_accepted_in_job = 0;   // 이번 작업에서 받은 nibble 수 (10이어야 함)
    integer   output_nibbles_seen    = 0;   // 0: 출력 전, 1: 첫 nibble 받음
    reg [3:0] first_output_nibble;
    integer   last_input_cycle       = 0;
    integer   job_first_input_cycle  = -1;
    integer   last_response_cycles   = 0;   // 마지막 입력 -> 첫 출력 (클록 수)
    integer   max_response_cycles    = 0;
    reg       host_in_reset          = 1;

    always @(posedge CLK) begin
        cycle_count = cycle_count + 1;

        if (!RST_N || host_in_reset) begin
            // reset 중: 받던 바이트와 출력은 모두 버림
            inputs_accepted_in_job = 0;
            output_nibbles_seen    = 0;
        end else begin
            // ---- 입력 수신 관찰 ----
            if (IN_VALID && IN_READY) begin
                if (OUT_VALID) begin
                    $display("ERR %0d: input accepted during output", cycle_count);
                    error_count = error_count + 1;
                end
                if (inputs_accepted_in_job == 0) job_first_input_cycle = cycle_count;
                inputs_accepted_in_job = inputs_accepted_in_job + 1;
                last_input_cycle       = cycle_count;
            end

            // ---- 출력 관찰 ----
            if (OUT_VALID) begin
                if (output_nibbles_seen == 0) begin
                    // 첫 번째(낮은) nibble
                    first_output_nibble  = OUT;
                    output_nibbles_seen  = 1;
                    last_response_cycles = cycle_count - last_input_cycle;
                    if (last_response_cycles > max_response_cycles)
                        max_response_cycles = last_response_cycles;
                    if (last_response_cycles > 32) begin
                        $display("ERR: response %0d clocks > 32", last_response_cycles);
                        error_count = error_count + 1;
                    end
                    if (inputs_accepted_in_job != 10) begin
                        $display("ERR %0d: %0d inputs accepted before output (expect 10)",
                                 cycle_count, inputs_accepted_in_job);
                        error_count = error_count + 1;
                    end
                end else begin
                    // 두 번째(높은) nibble: 합쳐서 채점
                    check_result({OUT, first_output_nibble});
                    output_nibbles_seen    = 0;
                    inputs_accepted_in_job = 0;
                end
            end else if (output_nibbles_seen == 1) begin
                $display("ERR %0d: two output nibbles not consecutive", cycle_count);
                error_count = error_count + 1;
                output_nibbles_seen = 0;
            end
        end
    end

    task check_result(input [7:0] received);
        reg [7:0] expected;
        begin
            if (expected_read_pos == expected_write_pos) begin
                $display("ERR %0d: unexpected output %02h", cycle_count, received);
                error_count = error_count + 1;
            end else begin
                expected = expected_queue[expected_read_pos % 1024];
                expected_read_pos = expected_read_pos + 1;
                results_checked   = results_checked + 1;
                if (received !== expected || received[6] !== 1'b0) begin
                    error_count = error_count + 1;
                    if (error_count < 20)
                        $display("ERR %0d: got %02h, expected %02h (tie=%b d=%0d cost=%0d)",
                                 cycle_count, received, expected,
                                 expected[7], expected[5:4], expected[3:0]);
                end
            end
        end
    endtask

    // =========================================================================
    // 가짜 호스트
    // =========================================================================
    integer gap_percent = 0;           // nibble 사이에 쉬는 확률 (%)
    integer random_seed = 32'h2_2026;  // 고정 seed -> 매번 같은 난수 (재현 가능)

    // nibble 하나 보내기
    task send_nibble(input [3:0] nibble);
        begin
            // 일부러 쉬는 클록 끼워 넣기 (입력 공백 시험)
            while (gap_percent > 0 && ($unsigned($random(random_seed)) % 100) < gap_percent) begin
                IN_VALID = 0;
                IN = $unsigned($random(random_seed));   // 쓰레기 값: VALID=0이면 무시되어야 함
                @(negedge CLK);
            end
            IN       = nibble;
            IN_VALID = 1;
            while (!IN_READY) @(negedge CLK);   // 칩이 바쁘면 값을 유지한 채 기다림
            @(negedge CLK);                     // 그 사이 상승 에지에서 칩이 받아감
            IN_VALID = 0;
        end
    endtask

    // 바이트 하나 보내기: 낮은 nibble 먼저
    task send_byte(input [7:0] value);
        begin
            send_nibble(value[3:0]);
            send_nibble(value[7:4]);
        end
    endtask

    // 작업 하나 보내기: 기대값을 줄에 넣고 L, R0~R3 전송
    task send_job(input [7:0] L, input [7:0] R0, input [7:0] R1, input [7:0] R2, input [7:0] R3);
        begin
            expected_queue[expected_write_pos % 1024] = reference_model(L, R0, R1, R2, R3);
            expected_write_pos = expected_write_pos + 1;
            send_byte(L); send_byte(R0); send_byte(R1); send_byte(R2); send_byte(R3);
        end
    endtask

    // 보낸 작업의 결과가 모두 나올 때까지 대기
    task wait_all_results;
        integer waited;
        begin
            waited = 0;
            while (expected_read_pos != expected_write_pos && waited < 200) begin
                @(negedge CLK); waited = waited + 1;
            end
            if (expected_read_pos != expected_write_pos) begin
                $display("ERR: timeout waiting for result");
                error_count = error_count + 1;
                expected_read_pos = expected_write_pos;
            end
        end
    endtask

    // reset: RST_N=0을 hold_edges 상승 에지 동안 유지, 하강 에지에서 해제, 2클록 대기
    task apply_reset(input integer hold_edges);
        integer k;
        begin
            @(negedge CLK);
            RST_N = 0; IN_VALID = 0; host_in_reset = 1;
            for (k = 0; k < hold_edges; k = k + 1) @(negedge CLK);
            RST_N = 1;
            expected_read_pos = expected_write_pos;   // 끝나지 못한 작업의 기대값은 버림
            @(negedge CLK); @(negedge CLK);
            host_in_reset = 0;
            inputs_accepted_in_job = 0;
            output_nibbles_seen    = 0;
        end
    endtask

    // 1이 num_ones개 있는 8비트 마스크 (rotate만큼 회전)
    //   R = L ^ 마스크 로 만들면 cost = num_ones 가 정확히 나옴
    function [7:0] mask_with_ones(input [3:0] num_ones, input [2:0] rotate);
        reg [7:0] mask;
        begin
            mask = (num_ones >= 8) ? 8'hFF : ((8'd1 << num_ones) - 8'd1);
            mask_with_ones = (mask << rotate) | (mask >> (8 - rotate));
        end
    endfunction

    // =========================================================================
    // 시험 시나리오 (위에서부터 차례로 실행)
    // =========================================================================
    integer   i, j, cost0, cost1, cost2, cost3, reset_delay;
    reg [7:0] L;
    integer   job1_start_cycle, job2_start_cycle;

    initial begin
        // ---- 0. 초기 reset ----
        apply_reset(4);

        // ---- 1. 지연 시간: 쉬지 않고 두 작업을 연달아 ----
        gap_percent = 0;
        send_job(8'hA9, 8'h00, 8'h11, 8'h22, 8'h33);
        job1_start_cycle = job_first_input_cycle;
        send_job(8'h00, 8'h01, 8'h03, 8'h07, 8'h0F);
        job2_start_cycle = job_first_input_cycle;
        wait_all_results;
        $display("[latency] start interval = %0d clocks (expect 53), last input -> first output = %0d clocks (expect 11)",
                 job2_start_cycle - job1_start_cycle, last_response_cycles);
        if (job2_start_cycle - job1_start_cycle != 53) error_count = error_count + 1;
        if (last_response_cycles != 11)                error_count = error_count + 1;

        // ---- 2. 경계 시험 ----
        L = 8'h5A;
        send_job(L, L^mask_with_ones(1,0), L^mask_with_ones(1,3), L, L^mask_with_ones(4,0)); // 비용 [1,1,0,4]: 동률 해제
        send_job(8'h00, 8'h80, 8'hFF, 8'hFF, 8'hFF);       // XOR=80: 마지막 비트만 다름
        send_job(L, L^8'hFF, L^8'h7F, L^8'h3F, L^8'h01);   // 마지막 후보만 우승
        send_job(L, L^8'h03, L^8'h03, L^8'hFF, L^8'hFF);   // 2개 동률
        send_job(L, L^8'hFF, L^8'h01, L^8'h02, L^8'h04);   // 3개 동률
        send_job(L, L, L, L, L);                           // 4개 동률, 비용 0
        send_job(L, ~L, ~L, ~L, ~L);                       // 4개 동률, 비용 8
        send_job(L, L^8'h01, L^8'h03, L^8'h01, L^8'h00);   // 동률 뒤 마지막에 해제
        send_job(L, ~L, ~L, ~L, ~L);                       // 이전 결과가 남지 않는지
        // 학습 가이드 12쪽 예제 (L=A9): 기대 20, 90, 88
        send_job(8'hA9, 8'hA8, 8'h29, 8'hA9, 8'hFF);
        send_job(8'hA9, 8'hAA, 8'hA9, 8'hAE, 8'hA9);
        send_job(8'hA9, 8'h56, 8'h56, 8'h56, 8'h56);
        wait_all_results;
        $display("[boundary] checked %0d, errors %0d", results_checked, error_count);

        // ---- 3. 비용 조합 6,561개 (9 x 9 x 9 x 9), 실제 5바이트 패킷으로 ----
        for (cost0 = 0; cost0 < 9; cost0 = cost0 + 1)
        for (cost1 = 0; cost1 < 9; cost1 = cost1 + 1)
        for (cost2 = 0; cost2 < 9; cost2 = cost2 + 1)
        for (cost3 = 0; cost3 < 9; cost3 = cost3 + 1) begin
            L = $unsigned($random(random_seed));
            send_job(L, L ^ mask_with_ones(cost0, $unsigned($random(random_seed))),
                        L ^ mask_with_ones(cost1, $unsigned($random(random_seed))),
                        L ^ mask_with_ones(cost2, $unsigned($random(random_seed))),
                        L ^ mask_with_ones(cost3, $unsigned($random(random_seed))));
        end
        wait_all_results;
        $display("[6561 cost combos] checked %0d, errors %0d", results_checked, error_count);

        // ---- 4. L/R0 65,536쌍 (popcount 256 전수 포함). R1~R3 = ~L 이라 비용 8 ----
        if (RUN_FULL_PAIRS) begin
            for (i = 0; i < 256; i = i + 1)
                for (j = 0; j < 256; j = j + 1)
                    send_job(i, j, ~i, ~i, ~i);
            wait_all_results;
            $display("[65536 L/R pairs] checked %0d, errors %0d", results_checked, error_count);
        end

        // ---- 5. 무작위 10,000작업: 입력 공백 30%, 계산 중에는 VALID 유지한 채 대기 ----
        gap_percent = 30;
        for (i = 0; i < 10000; i = i + 1) begin
            L = $unsigned($random(random_seed));
            // 완전 무작위면 비용이 3~5에 몰리므로, 일부는 L과 비슷하게 만들어 낮은 비용도 시험
            send_job(L,
                     (i % 3 == 0) ? L ^ mask_with_ones($unsigned($random(random_seed)) % 3, $unsigned($random(random_seed)))
                                  : $unsigned($random(random_seed)),
                     $unsigned($random(random_seed)),
                     (i % 5 == 0) ? L : $unsigned($random(random_seed)),
                     $unsigned($random(random_seed)));
        end
        wait_all_results;
        $display("[random 10000] checked %0d, errors %0d, max response %0d clocks",
                 results_checked, error_count, max_response_cycles);

        // ---- 6. reset 복구: 작업 시작 후 reset_delay 클록째에 reset ----
        //      (nibble 사이, 비트 세기 각 단계, 비교, 출력 중을 모두 지나감)
        gap_percent = 0;
        for (reset_delay = 0; reset_delay < 56; reset_delay = reset_delay + 1) begin
            // 두 일을 동시에 시작하고, 먼저 끝난 쪽이 블록 전체를 멈춤 (Verilog-2001 방식)
            fork : send_or_interrupt
                begin
                    send_job(8'hC3, 8'h3C, 8'hC0, 8'hC3, 8'h00);   // 보내는 도중에
                    disable send_or_interrupt;
                end
                begin
                    repeat (reset_delay) @(negedge CLK);          // 이 시간이 지나면
                    disable send_or_interrupt;                    // 전송을 강제로 중단
                end
            join
            apply_reset(4 + (reset_delay % 3));                 // reset 4~6클록
            send_job(8'h0F, 8'h0E, 8'hF0, 8'h0F, 8'h1F);        // reset 후 정상 동작 확인
            wait_all_results;
        end
        $display("[reset recovery] checked %0d, errors %0d", results_checked, error_count);

        // ---- 최종 판정 ----
        $display("==================================================");
        if (error_count == 0) $display("PASS : %0d results checked", results_checked);
        else                  $display("FAIL : %0d errors / %0d results", error_count, results_checked);
        $display("==================================================");
        $finish;
    end
endmodule

`default_nettype wire
