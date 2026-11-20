// Optional diagnostics for the original DISPATCH hierarchy. Pin verdicts do not use these values.
task report_dispatch_phase(input integer target, input integer width);
    $display("PHASE t=%0d w=%0d state=%0d byte=%0d core=%0d idx=%0d bit=%0d",
             target, width, dut.state, dut.byte_index, dut.u_core.core_state,
             dut.u_core.current_index, dut.u_core.bits_counted);
endtask
