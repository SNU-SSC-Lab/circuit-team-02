set_thread_count 4
read_db $::env(RC_DB)
set_routing_layers -signal MET1-MET3 -clock MET1-MET3
drt::check_drc -output_file markers.rpt
set stream [open markers.rpt r]
set report [read $stream]
close $stream
set count [regexp -all -line {^violation type:} $report]
puts "Restored ODB internal marker report: Number of violations = $count"
