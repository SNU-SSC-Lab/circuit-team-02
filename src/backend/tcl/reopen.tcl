# Fresh OpenROAD process. Run with private paths in T2_DB and T2_INVENTORY.
read_db $::env(T2_DB)
source $::env(T2_INVENTORY)
if {[info exists ::env(T2_LIBERTY)] && [info exists ::env(T2_SDC)]} {
    read_liberty $::env(T2_LIBERTY)
    read_sdc $::env(T2_SDC)
    if {[llength [get_clocks CORE_CLK]] != 1} { error "Reopen failed to recover CORE_CLK" }
    set_propagated_clock [get_clocks CORE_CLK]
    write_sdc reopened.sdc
    check_setup -verbose > constraint_coverage.rpt
}
set failed 0
set fp [open reopen_checks.rpt w]
if {[catch {check_placement -verbose} placement]} {
    puts $fp "PLACEMENT FAIL $placement"
    set failed 1
} else { puts $fp "PLACEMENT PASS" }
foreach net {VDD VSS} {
    if {[catch {check_power_grid -net $net} power]} {
        puts $fp "$net FAIL $power"
        set failed 1
    } else { puts $fp "$net PASS" }
}
close $fp
puts "REOPENED [file tail $::env(T2_DB)]"
if {$failed} { exit 2 }
