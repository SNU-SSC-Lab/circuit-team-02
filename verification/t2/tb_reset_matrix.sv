`timescale 1ns/1ps
`default_nettype none
module tb_reset_matrix;
    reg CLK=0,RST_N=0,ref_rst=0,IN_VALID=0;
    reg [3:0] IN=0;
    wire IN_READY,OUT_VALID,ref_ready,ref_valid;
    wire [3:0] OUT,ref_out;
    t2_top dut(.*);
    // Timing witness receives exactly the same offers before injection.
    // It supplies a physical accepted anchor even for the reset/first-offer collision.
    t2_top witness(.CLK(CLK),.RST_N(ref_rst),.IN(IN),.IN_VALID(IN_VALID),
                   .IN_READY(ref_ready),.OUT_VALID(ref_valid),.OUT(ref_out));
    always #50 CLK=~CLK;
    integer clock_index=0;
    always @(negedge CLK) clock_index=clock_index+1;
    integer start_target=0,stop_target=54,start_width=4,stop_width=6,t,w;
    integer scenarios=0,recoveries=0,leaking_cases=0,ready_cases=0,post_valid_edges=0;
    reg recovery_only=0;
    reg [39:0] original_vector,recovery_vector;
    reg [7:0] original_answer,recovery_answer;

    function [3:0] nibble(input [39:0] word,input integer n);
        nibble=word[(4-n/2)*8+4*(n%2) +: 4];
    endfunction
`ifdef T2_DISPATCH_COVERAGE
`include "dispatch_coverage.svh"
`endif

    task require_known;
        if ((^IN_READY===1'bx)||(^OUT_VALID===1'bx)||(OUT_VALID===1'b1 && ^OUT===1'bx))
            $fatal(1,"RESET_CONTROL_OR_DATA_XZ t=%0d w=%0d",t,w);
    endtask

    task trial(input integer target,input integer width);
        integer e,k,accepted,seen,anchor,dut_anchor,now_clock;
        integer cancelled_inputs,prior_outputs,strict_valid,strict_ready,pulse_count;
        integer fresh_inputs,fresh_outputs,cycles,last_accept,low_cycle,elapsed,acq;
        integer last_prefix_low;
        reg [3:0] low;
        reg [39:0] recovered;
        begin
            // The previous scenario has ended on a falling edge.
            RST_N=0; ref_rst=0; IN_VALID=0; IN=4'hx;
            repeat(6) @(negedge CLK);
            RST_N=1; ref_rst=1; acq=0;
            while ((IN_READY!==1'b1 || ref_ready!==1'b1) && acq<12) begin @(negedge CLK); acq=acq+1; end
            if (IN_READY!==1'b1 || ref_ready!==1'b1) $fatal(1,"RESET_INITIAL_READY_TIMEOUT t=%0d",target);
            accepted=0; seen=0; last_prefix_low=-1; anchor=-1; dut_anchor=-1;
            strict_valid=0; strict_ready=0; pulse_count=0;
            for (e=0;e<target+width;e=e+1) begin
                if (e<=target) begin
                    IN_VALID=1; IN=nibble(original_vector,accepted%10);
                end else begin IN_VALID=0; IN=4'hx; end
                if (e==target) RST_N=0;
                @(posedge CLK);
                now_clock=clock_index;
                require_known;
                if(e==0) begin
                    if(!(ref_ready===1'b1 && IN_VALID===1'b1 && ref_rst===1'b1))
                        $fatal(1,"MISSING_REFERENCE_ACCEPT");
                    anchor=now_clock;
                    if(RST_N===1'b1 && IN_READY===1'b1 && IN_VALID===1'b1) dut_anchor=now_clock;
                end
                if(e<target && ({IN_READY,OUT_VALID} !== {ref_ready,ref_valid} || (OUT_VALID && OUT!==ref_out))) $fatal(1,"DIVERGED_BEFORE_INJECTION");
                if(e==target) begin
                    if (now_clock-anchor!=target || (target>0 && dut_anchor!=anchor)) $fatal(1,"TARGET_NOT_REACHED");
                    cancelled_inputs=accepted%10; prior_outputs=seen;
                    $display("TARGET t=%0d w=%0d actual=%0d anchor=%0d dut_anchor=%0d accepted=%0d outputs=%0d ready=%b valid=%b offer=%b",
                         target,width,now_clock-anchor,anchor,dut_anchor,accepted,seen,IN_READY,OUT_VALID,IN_VALID);
`ifdef T2_DISPATCH_COVERAGE
                    report_dispatch_phase(target,width);
`endif
                end
                if (RST_N===1'b1) begin
                    if (IN_VALID===1'b1 && IN_READY===1'b1) accepted=accepted+1;
                    if (OUT_VALID===1'b1) begin
                        if (accepted<10*(seen/2+1) || (seen%2==0 && OUT!==original_answer[3:0]) || (seen%2==1 && (OUT!==original_answer[7:4] || e!=last_prefix_low+1)))
                            $fatal(1,"PREFIX_OUTPUT t=%0d e=%0d",target,e);
                        if (seen%2==0) last_prefix_low=e;
                        seen=seen+1;
                    end
                end else begin
                    pulse_count=pulse_count+1;
                    $display("PRE t=%0d w=%0d e=%0d ready=%b valid=%b out=%h",target,width,e,IN_READY,OUT_VALID,OUT);
                    #1;
                    require_known;
                    if(OUT_VALID!==1'b0) strict_valid=strict_valid+1;
                    if(IN_READY!==1'b0) strict_ready=strict_ready+1;
                    $display("POST t=%0d w=%0d e=%0d ready=%b valid=%b out=%h",target,width,e,IN_READY,OUT_VALID,OUT);
                end
                @(negedge CLK);
            end
            if (pulse_count!=width) $fatal(1,"PULSE_WIDTH_ERROR");
            // Keep the bus idle longer than the response bound. An uncancelled result is visible.
            RST_N=1; IN_VALID=0; IN=4'hx;
            for(k=0;k<36;k=k+1) begin
                @(posedge CLK); require_known;
                if(OUT_VALID!==1'b0) $fatal(1,"STALE_AFTER_RESET t=%0d w=%0d",target,width);
                @(negedge CLK);
            end
            fresh_inputs=0; fresh_outputs=0; cycles=0; recovered=0; last_accept=-1; low_cycle=-1;
            while(fresh_outputs<2 && cycles<2034) begin
                IN_VALID=(fresh_inputs<10);
                IN=IN_VALID?nibble(recovery_vector,fresh_inputs):4'hx;
                @(posedge CLK); require_known; cycles=cycles+1;
                if(IN_VALID===1'b1 && IN_READY===1'b1) begin
                    recovered[(4-fresh_inputs/2)*8+4*(fresh_inputs%2) +: 4]=IN;
                    fresh_inputs=fresh_inputs+1; last_accept=cycles;
                end
                if(OUT_VALID===1'b1) begin
                    if(fresh_inputs!=10 || IN_READY!==1'b0) $fatal(1,"RECOVERY_EARLY_OUTPUT t=%0d",target);
                    if(fresh_outputs==0) begin
                        low=OUT; low_cycle=cycles;
                        if(cycles-last_accept>32) $fatal(1,"RECOVERY_RESPONSE_TIMEOUT");
                    end else if({OUT,low}!==recovery_answer || cycles!=low_cycle+1) $fatal(1,"RECOVERY_RESULT_MISMATCH");
                    fresh_outputs=fresh_outputs+1;
                end
                if(fresh_inputs==10 && fresh_outputs==0 && cycles-last_accept>32) $fatal(1,"RECOVERY_RESPONSE_TIMEOUT");
                @(negedge CLK);
            end
            if(fresh_inputs!=10 || fresh_outputs!=2 || recovered!==recovery_vector) $fatal(1,"RECOVERY_INPUT_OR_RESULT_TIMEOUT t=%0d w=%0d",target,width);
            IN_VALID=0; IN=4'hx;
            for(k=0;k<34;k=k+1) begin
                @(posedge CLK); require_known; if(OUT_VALID!==1'b0) $fatal(1,"DUPLICATE_AFTER_RECOVERY"); @(negedge CLK);
            end
            scenarios=scenarios+1; recoveries=recoveries+1;
            if(strict_valid>0) leaking_cases=leaking_cases+1;
            if(strict_ready>0) ready_cases=ready_cases+1;
            post_valid_edges=post_valid_edges+strict_valid;
            $display("TRIAL t=%0d w=%0d width_seen=%0d leak_edges=%0d ready_edges=%0d stale=0 fresh_in=%0d fresh_out=%0d result=%02h latency=%0d",
                        target,width,pulse_count,strict_valid,strict_ready,fresh_inputs,fresh_outputs,recovery_answer,low_cycle-last_accept);
        end
    endtask

    initial begin
        if (!$value$plusargs("before=%h",original_vector) || !$value$plusargs("before_exp=%h",original_answer) ||
            !$value$plusargs("fresh=%h",recovery_vector) || !$value$plusargs("fresh_exp=%h",recovery_answer)) $fatal(1,"RESET_TEST_ARGUMENTS");
        if ($value$plusargs("target=%d",start_target)) stop_target=start_target;
        if ($value$plusargs("width=%d",start_width)) stop_width=start_width;
        recovery_only=$test$plusargs("recovery_only");
        if (start_target<0 || stop_target>54 || start_width<4 || stop_width>6) $fatal(1,"RESET_TEST_RANGE");
        @(negedge CLK);
        for(w=start_width;w<=stop_width;w=w+1)
            for(t=start_target;t<=stop_target;t=t+1) trial(t,w);
        $display("RESET_MATRIX cases=%0d recoveries=%0d valid_leak_cases=%0d ready_cases=%0d leaked_edges=%0d",scenarios,recoveries,leaking_cases,ready_cases,post_valid_edges);
        if(!recovery_only && leaking_cases>0) $fatal(1,"STRICT_RESET_CONTRACT");
        $display("RESET_COMPLETED cases=%0d recovery_only=%0d",scenarios,recovery_only); $finish;
    end
    initial begin #100000000; $fatal(1,"RESET_MATRIX_WATCHDOG"); end
endmodule
`default_nettype wire
