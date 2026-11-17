# add_mic_to_bd.tcl - merge the MAX9814 / XADC microphone block into the Ouroboros block design and rebuild.
#
#   vivado -mode batch -source rtl/add_mic_to_bd.tcl           (normally via add_mic_to_bd.bat)
#
# Environment (all optional):
#   OURO_REPO  repo root holding vivado_proj/                       (default G:/Ouroboros2)
#   OURO_MIC_RTL  folder with mic_axi.v, mic_axi_core.v, xadc_mic.v, mic_pins.xdc   (default: this script's folder)
#   OURO_JOBS  parallel jobs                                         (default 4)
#
# Result: block design gets  mic_axi_0  (AXI4-Lite slave at 0x43C10000, 4 KB) on a second interconnect port, the XADC analog
# pins vauxp15 / vauxn15 are brought out and constrained to H22 / G22.  Rebuilds the bitstream and exports the XSA.
# The old bitstream / XSA are saved once to vivado_proj/backup_before_mic/.

proc env_or {name default} {
    if {[info exists ::env($name)] && $::env($name) ne ""} { return $::env($name) }
    return $default
}
proc fail {msg} { puts "MIC-MERGE ERROR: $msg"; exit 1 }
# Vivado on this machine now and then fails to read one of its own data files ("couldn't read file ...: invalid argument",
# a different file every time).  The idempotent steps are simply tried again.
proc retry {script {n 5}} {
    for {set i 1} {$i <= $n} {incr i} {
        if {![catch {uplevel 1 $script} err]} { return }
        puts "RETRY $i/$n after: [string range $err 0 160]"
        after 4000
    }
    error $err
}
proc banner {msg} { puts "\n=================================================="; puts " $msg"; puts "==================================================" }

set here  [file dirname [file normalize [info script]]]
set repo  [file normalize [env_or OURO_REPO "G:/Ouroboros2"]]
set rtl   [file normalize [env_or OURO_MIC_RTL $here]]
set jobs  [env_or OURO_JOBS 4]
set proj_dir "$repo/vivado_proj"
set bd_name  ouroboros_system
set mic_base 0x43C10000
# OURO_STAGES=a (project + block design + wrapper), b (implementation + export), default ab
set stages [env_or OURO_STAGES ab]

foreach f [list "$proj_dir/ouroboros.xpr" "$rtl/mic_axi.v" "$rtl/mic_axi_core.v" "$rtl/xadc_mic.v" "$rtl/mic_pins.xdc"] {
    if {![file exists $f]} { fail "missing: $f" }
}

# ------------------------------------------------------------ backup (once)
set bk "$proj_dir/backup_before_mic"
if {![file exists $bk]} {
    file mkdir $bk
    foreach f {ouroboros.bit ouroboros.xsa} { if {[file exists "$proj_dir/$f"]} { file copy "$proj_dir/$f" "$bk/$f" } }
    puts "backup: $bk"
}

banner "1/5  Opening the project, adding the microphone RTL"
open_project "$proj_dir/ouroboros.xpr"
if {[string match *a* $stages]} { retry { open_bd_design [get_files "$bd_name.bd"] } }
set have [get_files -quiet mic_axi.v]
if {[string match *a* $stages] && $have eq ""} {
    add_files -norecurse [list "$rtl/mic_axi.v" "$rtl/mic_axi_core.v" "$rtl/xadc_mic.v"]
    add_files -fileset constrs_1 -norecurse "$rtl/mic_pins.xdc"
}
update_compile_order -fileset sources_1

if {[string match *a* $stages]} {
banner "2/5  Block design: mic_axi_0 + second AXI master port + external analog pins"
if {[get_bd_cells -quiet mic_axi_0] eq ""} {
    create_bd_cell -type module -reference mic_axi mic_axi_0
    set ic [get_bd_cells axi_interconnect_0]
    set_property CONFIG.NUM_MI {2} $ic
    connect_bd_net [get_bd_pins processing_system7_0/FCLK_CLK0] [get_bd_pins $ic/M01_ACLK] [get_bd_pins mic_axi_0/s_axi_aclk]
    connect_bd_net [get_bd_pins proc_sys_reset_0/peripheral_aresetn] [get_bd_pins $ic/M01_ARESETN] [get_bd_pins mic_axi_0/s_axi_aresetn]
    connect_bd_intf_net [get_bd_intf_pins $ic/M01_AXI] [get_bd_intf_pins mic_axi_0/S_AXI]
    make_bd_pins_external [get_bd_pins mic_axi_0/vauxp15] [get_bd_pins mic_axi_0/vauxn15]
    foreach {old new} {vauxp15_0 vauxp15 vauxn15_0 vauxn15} {
        if {[get_bd_ports -quiet $old] ne ""} { set_property name $new [get_bd_ports $old] }
    }
    assign_bd_address -offset $mic_base -range 4K -target_address_space [get_bd_addr_spaces processing_system7_0/Data] \
        [get_bd_addr_segs mic_axi_0/S_AXI/*]
}
retry { validate_bd_design }
save_bd_design
foreach s [get_bd_addr_segs -of_objects [get_bd_addr_spaces processing_system7_0/Data]] {
    puts "ADDRMAP [get_property NAME $s] offset=[get_property OFFSET $s] range=[get_property RANGE $s]"
}

banner "3/5  Wrapper, constraints"
retry { generate_target all [get_files "$bd_name.bd"] }
set old [get_files -quiet ${bd_name}_wrapper.v]
if {$old ne ""} { remove_files $old }
retry { make_wrapper -files [get_files "$bd_name.bd"] -top }
set wr [lindex [glob -nocomplain "$proj_dir/ouroboros.gen/sources_1/bd/$bd_name/hdl/${bd_name}_wrapper.v"] 0]
if {$wr eq ""} { fail "wrapper not generated" }
add_files -norecurse $wr
set_property top ${bd_name}_wrapper [current_fileset]
update_compile_order -fileset sources_1
}

if {![string match *b* $stages]} { puts "stage a done"; exit 0 }
banner "4/5  Synthesis + implementation + bitstream"
reset_run synth_1
launch_runs impl_1 -to_step write_bitstream -jobs $jobs
wait_on_run impl_1
set progress [get_property PROGRESS [get_runs impl_1]]
set status   [get_property STATUS   [get_runs impl_1]]
puts "impl_1: $status ($progress)"
if {$progress ne "100%" || ![string match "*Complete*" $status]} { fail "implementation did not finish: $status" }
open_run impl_1
set wns [get_property STATS.WNS [get_runs impl_1]]
puts "post-route worst negative slack (WNS): $wns ns"
if {$wns ne "" && $wns < 0} { puts "WARNING: timing not met (WNS $wns ns)" }
report_utilization -file "$proj_dir/utilization_mic.rpt"

banner "5/5  Export"
set bit "$proj_dir/ouroboros.runs/impl_1/${bd_name}_wrapper.bit"
if {![file exists $bit]} { fail "bitstream not found: $bit" }
file copy -force $bit "$proj_dir/ouroboros.bit"
set tmp "$proj_dir/ouroboros_mic_tmp.xsa"
file delete -force $tmp
if {[catch {write_hw_platform -fixed -force -include_bit -file $tmp} err] || ![file exists $tmp]} {
    fail "XSA export failed: $err (the previous ouroboros.xsa is untouched)"
}
file rename -force $tmp "$proj_dir/ouroboros.xsa"
puts "bitstream : $proj_dir/ouroboros.bit"
puts "xsa       : $proj_dir/ouroboros.xsa"
puts "MIC-MERGE OK"
exit 0
