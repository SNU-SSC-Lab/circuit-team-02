# Parameterized core PG implementation. Fill local profile from official PDK example.
# Review row orientation, rail extensions, stripe locations, vias and well/substrate
# contacts before enabling this flow. Do not publish copied PDK scripts.
add_global_connection -net VDD -inst_pattern .* -pin_pattern {^VDD$} -power
add_global_connection -net VSS -inst_pattern .* -pin_pattern {^VSS$} -ground
global_connect
set_voltage_domain -name CORE -power VDD -ground VSS
define_pdn_grid -name core_grid -voltage_domains CORE -pins {MET3}
add_pdn_stripe -grid core_grid -layer MET1 -width $cfg(pdn_rail_width_um) -followpins
add_pdn_stripe -grid core_grid -layer MET2 -width $cfg(pdn_vertical_width_um) -pitch $cfg(pdn_vertical_pitch_um) -spacing $cfg(pdn_vertical_spacing_um) -offset $cfg(pdn_vertical_offset_um)
add_pdn_stripe -grid core_grid -layer MET3 -width $cfg(pdn_horizontal_width_um) -pitch $cfg(pdn_horizontal_pitch_um) -spacing $cfg(pdn_horizontal_spacing_um) -offset $cfg(pdn_horizontal_offset_um)
add_pdn_connect -grid core_grid -layers {MET1 MET2}
add_pdn_connect -grid core_grid -layers {MET2 MET3}
pdngen -failed_via_report pdn_failed_vias.rpt
# Core PG only. Official GPIO/MPW pad integration remains a separate chip-top task.
