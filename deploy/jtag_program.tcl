# jtag_program.tcl — program PL bitstream + run app ELF over JTAG.
# Run via:  xsct jtag_program.tcl   (or double-click jtag_program.bat)

set BIT  {G:/Ouroboros2/vivado_proj/ouroboros.runs/impl_1/ouroboros_system_wrapper.bit}
set ELF  {G:/Ouroboros2/vitis_app/vitis_ws/ouroboros_app/build/ouroboros_app.elf}
set INIT {G:/Ouroboros2/vitis_app/vitis_ws/hw_platform/hw/sdt/ps7_init.tcl}

puts "=============================================="
puts " Ouroboros JTAG deploy"
puts "  bit : $BIT"
puts "  elf : $ELF"
puts "=============================================="

foreach f [list $BIT $ELF $INIT] {
    if {![file exists $f]} {
        puts "ERROR: missing file: $f"
        exit 1
    }
}

connect

puts "-- system reset --"
targets -set -filter {name =~ "APU*"}
rst -system
after 1000

puts "-- programming PL bitstream --"
targets -set -filter {name =~ "xc7z020*"}
fpga -f $BIT

puts "-- ps7 init --"
targets -set -filter {name =~ "*Cortex-A9 MPCore #0*"}
source $INIT
ps7_init
ps7_post_config

puts "-- downloading ELF --"
dow $ELF

puts "-- running --"
con

puts "=============================================="
puts " Done. Board is running. Open the UART client:"
puts "   python host_app.py --port COM8 --mnist-demo --no-wait"
puts "=============================================="
