# OpenDB structural inventory only. This is NOT DRC, LVS or parasitic extraction.
set block [ord::get_db_block]
set out [open db_inventory.rpt w]
puts $out "SCOPE CORE_DATABASE_STRUCTURE_NOT_SIGNOFF"
set unplaced 0
set missing_wire 0
set pg_pins 0
set disconnected_pg 0
set wrong_pg 0
foreach inst [$block getInsts] {
    set status [$inst getPlacementStatus]
    if {$status ni {PLACED FIRM LOCKED COVER}} {incr unplaced}
    foreach term [$inst getITerms] {
        if {[$term getSigType] in {POWER GROUND}} {
            incr pg_pins
            set net [$term getNet]
            if {$net eq "NULL" || $net eq ""} {
                incr disconnected_pg
                puts $out "UNCONNECTED_PG [$inst getName]/[[$term getMTerm] getName]"
            } elseif {[$net getName] ne [[$term getMTerm] getName]} {
                incr wrong_pg
            }
        }
    }
}
foreach net [$block getNets] {
    if {[$net getSigType] in {POWER GROUND}} {continue}
    set pins [expr {[llength [$net getITerms]] + [llength [$net getBTerms]]}]
    set wire [$net getWire]
    if {$pins > 1 && ($wire eq "NULL" || $wire eq "")} {
        incr missing_wire
        puts $out "MISSING_SIGNAL_WIRE [$net getName] $pins"
    }
}
puts $out "INSTANCES [llength [$block getInsts]]"
puts $out "NETS [llength [$block getNets]]"
puts $out "UNPLACED $unplaced"
puts $out "MULTIPIN_NET_WITHOUT_DBWIRE $missing_wire"
puts $out "PG_ITERM_COUNT $pg_pins"
puts $out "UNCONNECTED_PG $disconnected_pg"
puts $out "WRONG_PG_NET $wrong_pg"
puts $out "ROWS [llength [$block getRows]]"
puts $out "BTERMS [llength [$block getBTerms]]"
foreach n {VDD VSS} {
    set net [$block findNet $n]
    puts $out "SPECIAL_WIRES $n [llength [$net getSWires]]"
}
puts $out "NOTE dbWire presence alone does not prove electrical continuity or absence of shorts"
close $out
