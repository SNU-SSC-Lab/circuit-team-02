`timescale 1ns/1ps
`default_nettype none

// Independent receiver. Every output verdict and accepted nibble uses only external pins.
module tb_pins;
    reg CLK=0, RST_N=0, IN_VALID=0;
    reg [3:0] IN=0;
    wire IN_READY, OUT_VALID;
    wire [3:0] OUT;
    t2_top dut(.*);
    always #50 CLK=~CLK;

    string vectors, samples;
    integer fd, tap=0, case_limit, row=0, seed=0;
    integer cycle=0, inspected=0, done=0, inputs=0, outputs=0;
    integer count=0, last_input=-1, previous_start=-1, start_cycle=-1;
    integer interval_checks=0, latency_min=1000, latency_max=0, latency;
    integer held_cycles=0, idle_cycles=0, output_low_cycle=-1;
    reg active=0, pending=0, half_output=0, held=0, previous_no_gap=0;
    reg [3:0] held_data, low;
    reg [39:0] intended, gaps, observed=0;
    reg [7:0] expected, result_byte;
    integer mode=0;
    reg dispatch_timing=0;

    task fail(input string reason);
        begin
            $display("CHECK_FAIL %s row=%0d cycle=%0d seed=%08x intended=%010h sampled=%010h expected=%02h received=%02h accepted=%0d",
                     reason,row,cycle,seed,intended,observed,expected,result_byte,count);
            $fatal(1,"%s",reason);
        end
    endtask

    always @(posedge CLK) begin : receiver
        integer pos;
        cycle=cycle+1;
        if (active) begin
            inspected=inspected+1;
            if ((RST_N!==1'b1) || (^IN_VALID===1'bx) || (^IN_READY===1'bx) || (^OUT_VALID===1'bx))
                fail("CONTROL_XZ");
            if (held && ((IN_VALID!==1'b1) || (IN!==held_data))) fail("HOST_CHANGED_STALLED_INPUT");
            held=(IN_READY===1'b0 && IN_VALID===1'b1);
            if (held) begin held_data=IN; held_cycles=held_cycles+1; end
            if (IN_VALID===1'b0) idle_cycles=idle_cycles+1;
            if ((OUT_VALID===1'b1) && (IN_READY!==1'b0)) fail("READY_DURING_OUTPUT");

            if (IN_VALID===1'b1 && IN_READY===1'b1) begin
                if (!pending || count>=10) fail("EXTRA_INPUT");
                if (^IN===1'bx) fail("ACCEPTED_INPUT_XZ");
                if (count==0) begin
                    start_cycle=cycle;
                    if (previous_start>=0 && previous_no_gap && gaps==0) begin
                        interval_checks=interval_checks+1;
                        if (dispatch_timing && start_cycle-previous_start!=53) fail("DISPATCH_INTERVAL");
                    end
                    previous_start=start_cycle;
                    previous_no_gap=(gaps==0);
                end
                pos=(4-count/2)*8+(count%2)*4;
                observed[pos +: 4]=IN;
                count=count+1; inputs=inputs+1; last_input=cycle;
                if (count==10 && observed!==intended) fail("HOST_PACKET_MISMATCH");
            end
            if (pending && count==10 && !half_output && cycle-last_input>32) fail("RESPONSE_TIMEOUT");
            if (OUT_VALID===1'b1) begin
                if (!pending || count!=10) fail("UNEXPECTED_OR_EARLY_OUTPUT");
                if (^OUT===1'bx) fail("VALID_OUTPUT_XZ");
                outputs=outputs+1;
                if (!half_output) begin
                    low=OUT; half_output=1; output_low_cycle=cycle;
                    latency=cycle-last_input;
                    if (latency>32) fail("RESPONSE_OVER_32");
                    if (latency<latency_min) latency_min=latency;
                    if (latency>latency_max) latency_max=latency;
                    if (dispatch_timing && latency!=11) fail("DISPATCH_LATENCY");
                end else begin
                    result_byte={OUT,low};
                    if (result_byte!==expected || result_byte[6]!==1'b0 || result_byte[3:0]>8) fail("RESULT_MISMATCH");
                    if (tap!=0) $fdisplay(tap,"%0d %010h %02h %0d %0d %0d %0d",row,observed,result_byte,start_cycle,last_input,output_low_cycle,cycle);
                    half_output=0; pending=0; done=done+1; count=0;
                end
            end else if (half_output) fail("NONCONTIGUOUS_OUTPUT");
        end
    end

    task push(input [3:0] value,input integer gap);
        integer k;
        begin
            repeat(gap) begin IN_VALID=0; IN=4'hx; @(negedge CLK); end
            IN_VALID=1; IN=value;
            begin : wait_ready
                for(k=0;k<200;k=k+1) begin
                    @(posedge CLK);
                    if(IN_READY===1'b1) begin @(negedge CLK); IN_VALID=0; disable wait_ready; end
                    @(negedge CLK);
                end
                fail("INPUT_READY_TIMEOUT");
            end
        end
    endtask

    integer i, pos, waited, read_fields, trailing;
    initial begin
        dispatch_timing=$test$plusargs("dispatch_timing");
        if (!$value$plusargs("vectors=%s",vectors) || !$value$plusargs("cases=%d",case_limit) || case_limit<=0) fail("BAD_ARGUMENTS");
        if ($value$plusargs("seed=%h",seed)) begin end
        if ($value$plusargs("negative=%d",mode)) begin end
        fd=$fopen(vectors,"r"); if (!fd) fail("VECTOR_OPEN_FAILED");
        if ($value$plusargs("samples=%s",samples)) begin tap=$fopen(samples,"w"); if (!tap) fail("SAMPLE_OPEN_FAILED"); end
        repeat(4) @(negedge CLK); RST_N=1;
        repeat(2) @(negedge CLK); active=1;
        for(row=1;row<=case_limit;row=row+1) begin
            read_fields=$fscanf(fd,"%h %h %h",intended,expected,gaps);
            if (read_fields!=3) fail("VECTOR_TRUNCATED");
            if ((^intended===1'bx)||(^expected===1'bx)||(^gaps===1'bx)) fail("VECTOR_UNKNOWN");
            if(mode==1 && row==1) expected=expected^8'h01;
            pending=1; observed=0;
            for(i=0;i<10;i=i+1) begin
                pos=(4-i/2)*8+(i%2)*4;
                push(intended[pos +: 4],gaps[4*i +: 4]);
            end
            waited=0;
            while(pending && waited<80) begin @(negedge CLK); waited=waited+1; end
            if(pending || done!=row) fail("RESULT_WAIT_TIMEOUT");
        end
        trailing=$fgetc(fd);
        while(trailing==32 || trailing==9 || trailing==10 || trailing==13) trailing=$fgetc(fd);
        if (trailing!=-1) fail("EXTRA_VECTOR_DATA");
        $fclose(fd);
        repeat(40) @(negedge CLK);
        if (tap) $fclose(tap);
        if(done!=case_limit || inputs!=10*done || outputs!=2*done || half_output || pending || count!=0) fail("FINAL_ACCOUNTING");
        $display("TIMING min=%0d max=%0d interval_checks=%0d held=%0d idle=%0d",latency_min,latency_max,interval_checks,held_cycles,idle_cycles);
        $display("REVIEW_PASS cases=%0d checks=%0d inputs=%0d outputs=%0d max_latency=%0d",done,inspected,inputs,outputs,latency_max);
        $finish;
    end
    initial begin #2000000000; fail("GLOBAL_WATCHDOG"); end
endmodule
`default_nettype wire
