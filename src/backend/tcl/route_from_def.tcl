# Fresh router process uses the existing placed/CTS/filler DEF and routing guides.
# The additional via-access control needs a recent TritonRoute.
source platform.tcl
set_thread_count $cfg(threads)
read_lef private/tech.lef
read_lef private/cells.lef
read_liberty private/library.lib
read_def route_input.def
read_guides route.guide
set_routing_layers -signal MET1-MET3 -clock MET1-MET3
detailed_route -via_access_layer CONT -output_drc router_internal_violations.rpt -output_guide_coverage guide_coverage.rpt -drc_report_iter_step 5 -droute_end_iter $::env(T2_DETAIL_ITER)
write_db route.odb
write_def route.def
write_verilog -remove_cells {FILLX1 FILLX2 FILLX3 FILLX4} route.v
source db_inventory.tcl
set fp [open stage_done.txt w]
puts $fp route
close $fp
