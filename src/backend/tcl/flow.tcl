# Candidate OpenROAD core flow. Stop BEFORE official DRC/LVS/PEX.
# Run from a new private attempt directory, not the Git worktree.
# Validate command options against the pinned local binary's help before first run.
source platform.tcl
set stop $::env(T2_STOP)
set_thread_count $cfg(threads)
proc checkpoint {name} {
    write_db ${name}.odb
    write_def ${name}.def
    write_verilog -remove_cells {FILLX1 FILLX2 FILLX3 FILLX4} ${name}.v
    if {$::stop eq $name} {
        set fp [open stage_done.txt w]
        puts $fp $name
        close $fp
        exit 0
    }
}
proc provisional_timing {name} {
    # Tool report only: wire estimates are NOT extracted RC or sign-off.
    report_checks -path_delay min_max -fields {slew capacitance input_pin net} > ${name}_estimated_timing.rpt
    report_check_types -max_slew -max_capacitance -max_fanout -violators > ${name}_electrical_limits.rpt
    tee -file ${name}_setup_slack.rpt { report_worst_slack -max }
    tee -file ${name}_hold_slack.rpt { report_worst_slack -min }
    check_setup -verbose > ${name}_constraint_coverage.rpt
}
read_lef private/tech.lef
read_lef private/cells.lef
read_liberty private/library.lib
read_verilog mapped.v
link_design $cfg(top)
# set_units only CHECKS units in OpenSTA. set_cmd_units changes them.
# Stop on unsupported API instead of silently interpreting ohms as kilo-ohms.
set_cmd_units -time ns -resistance ohm -capacitance pF -voltage V -current A
tee -file command_units.rpt { report_units }
source constraints.tcl
write_sdc t2_top.sdc
# Preliminary cell-only timing: not placed/routed timing and not sign-off.
provisional_timing linked_cell_only
initialize_floorplan -site $cfg(site) -die_area $cfg(die_um) -core_area $cfg(core_um)
# make_tracks uses the imported LEF pitch/offset. Inspect MET3 offset discrepancy.
make_tracks
# Core boundary pins, NOT package pad numbers. Actual chip integration must remap them.
place_pins -hor_layers {MET3} -ver_layers {MET2}
repair_tie_fanout -separation 0 TIEHIX1/Y
repair_tie_fanout -separation 0 TIELOX1/Y
source pdn.tcl
checkpoint floorplan

if {[info exists cfg(padding_sites)] && $cfg(padding_sites)>0} {
    set_placement_padding -global -left $cfg(padding_sites) -right $cfg(padding_sites)
}
global_placement -density $cfg(density)
detailed_placement
check_placement -verbose
checkpoint placement

# Explicit engineering wire RC required; ohm/pF per micron after set_cmd_units.
# Confirm command_units.rpt; this is still an estimate, not PEX.
set_wire_rc -signal -resistance $cfg(signal_res_ohm_per_um) -capacitance $cfg(signal_cap_pf_per_um)
set_wire_rc -clock -resistance $cfg(clock_res_ohm_per_um) -capacitance $cfg(clock_cap_pf_per_um)
estimate_parasitics -placement
# Characterization upper bounds lie within the official TT clock-buffer tables.
configure_cts_characterization -max_slew 2.2 -max_cap 1.0
clock_tree_synthesis -root_buf CLKBUFX2 -buf_list {CLKBUFX2 CLKBUFX4}
set_propagated_clock [all_clocks]
repair_clock_nets
detailed_placement
estimate_parasitics -placement
# Preserve FF/function/interface; buffering/resizing must be regression checked.
repair_timing -setup
repair_timing -hold
detailed_placement
global_connect
check_placement -verbose
provisional_timing cts
checkpoint cts

# Global-routing estimates use layer RC, not only average set_wire_rc values.
foreach layer {MET1 MET2 MET3} {
    set_layer_rc -layer $layer -resistance $cfg(layer_${layer}_res_ohm_per_um) -capacitance $cfg(layer_${layer}_cap_pf_per_um)
}
# Retain local version's reported layer/via values; review omission of via RC.
set rc_file [open estimated_layer_rc.rpt w]
foreach layer {MET1 MET2 MET3} {
    puts $rc_file "$layer $cfg(layer_${layer}_res_ohm_per_um) ohm/um $cfg(layer_${layer}_cap_pf_per_um) pF/um"
}
close $rc_file
foreach cut {VIA1 VIA2} {
    set_layer_rc -via $cut -resistance 1.5
}
set_routing_layers -signal MET1-MET3 -clock MET1-MET3
set_global_routing_layer_adjustment MET1-MET3 0.5
global_route -guide_file route.guide -congestion_iterations 50
estimate_parasitics -global_routing
provisional_timing global_route
write_db global_route.odb
write_def global_route.def
write_verilog global_route.v
# Filler insertion and route reports are implementation checks, not official DRC/LVS.
set_placement_padding -global -left 0 -right 0
filler_placement {FILLX4 FILLX3 FILLX2 FILLX1}
global_connect
check_placement -verbose
# Permit legal planar MET1 approaches; original LEF pin shapes and obstructions stay in force.
write_def route_input.def
write_sdc t2_top.sdc
if {$::env(T2_SPLIT_DETAIL) eq "1"} { exit 0 }
detailed_route -output_drc router_internal_violations.rpt -output_guide_coverage guide_coverage.rpt -droute_end_iter 40
# No read_spef, extract_parasitics, write_spef, rcOut, Calibre/Assura/Netgen.
# No "final" timing claim from estimated wire RC.
write_sdc t2_top.sdc
tee -file routed_area.rpt { report_design_area }
source db_inventory.tcl
checkpoint route
error "Unexpected stop target"
