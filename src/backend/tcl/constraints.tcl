# Core interface, not a pad/package timing guarantee. Liberty time is ns.
create_clock -name CORE_CLK -period $cfg(clock_period_ns) [get_ports CLK]
set_clock_uncertainty $cfg(uncertainty_ns) [get_clocks CORE_CLK]
set din [get_ports {IN[0] IN[1] IN[2] IN[3] IN_VALID RST_N}]
set dout [get_ports {OUT[0] OUT[1] OUT[2] OUT[3] IN_READY OUT_VALID}]
if {[llength $din] != 6 || [llength $dout] != 6} {
    error "Port collection did not cover all six data/reset inputs and six outputs"
}
set_input_delay -clock CORE_CLK -max $cfg(input_max_ns) $din
set_input_delay -clock CORE_CLK -min $cfg(input_min_ns) $din
set_output_delay -clock CORE_CLK -max $cfg(output_max_ns) $dout
set_output_delay -clock CORE_CLK -min $cfg(output_min_ns) $dout
set_input_transition $cfg(input_transition_ns) $din
set_clock_transition $cfg(input_transition_ns) [get_clocks CORE_CLK]
set_load $cfg(output_load_pf) $dout
# RST_N remains timed. No blanket false paths, multicycle paths or clock relaxation.
