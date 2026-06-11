###############################################################################
# create_vitis_app.tcl
#
# Compatibility wrapper for Vitis 2025.1.
# The legacy XSCT project APIs now stall while launching the embedded Vitis
# backend on this machine, so delegate project creation to the supported
# Python CLI entrypoint.
#
# Supported direct command:
#   vitis -s create_vitis_app.py
#
# Legacy compatibility:
#   xsct create_vitis_app.tcl
###############################################################################

set script_dir [file normalize [file dirname [info script]]]
set py_script  [file normalize "$script_dir/create_vitis_app.py"]
set vitis_bat  [file normalize "$::env(RDI_BINROOT)/vitis.bat"]

puts "Delegating Vitis project creation to the supported Python CLI ..."
puts "  Script : $py_script"
puts "  Vitis  : $vitis_bat"

set cmd [list $::env(COMSPEC) /c $vitis_bat -s $py_script]
if {[catch {exec {*}$cmd} result options]} {
    if {$result ne ""} {
        puts $result
    }
    return -options $options $result
}

if {$result ne ""} {
    puts $result
}
