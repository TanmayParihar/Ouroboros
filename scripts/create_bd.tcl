###############################################################################
# create_bd.tcl
# Vivado block design automation for the Ouroboros SSM accelerator.
# Target : Numato Styx — Zynq-7020 (xc7z020clg484-1)
#
# Run from the Vivado Tcl console or batch mode:
#   vivado -mode batch -source scripts/create_bd.tcl -tclargs [proj_dir]
#
# What this script does
# ---------------------
# 1. Opens (or creates) the Vivado project at vivado_proj/ouroboros.xpr
# 2. Adds all RTL sources and the XDC constraints file
# 3. Packages ssm_axi_wrapper as a local AXI4-Lite IP (stored in ip_repo/)
# 4. Creates block design "ouroboros_system":
#      - Zynq PS7 configured for DDR3, UART1 via EMIO, SDIO0, FCLK_CLK0 @ 100 MHz
#      - AXI Interconnect (1 master, 1 slave)
#      - ssm_axi_wrapper_v1_0 IP at address 0x43C0_0000
# 5. Generates the HDL wrapper and sets it as the top-level source
# 6. Runs synthesis, implementation, bitstream generation, and exports .xsa
#
# After running this script, vivado_proj/ouroboros.xsa is generated automatically.
###############################################################################

# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------
set script_dir  [file normalize [file dirname [info script]]]
set repo_root   [file normalize "$script_dir/.."]
set proj_dir    [file normalize "$repo_root/vivado_proj"]
set ip_repo_dir [file normalize "$repo_root/ip_repo"]

# Optional: override project directory via command-line arg
if {[llength $argv] > 0} {
    set proj_dir [file normalize [lindex $argv 0]]
}

puts "============================================================"
puts "Ouroboros Vivado Block Design Generator"
puts "  Repo root : $repo_root"
puts "  Project   : $proj_dir"
puts "  IP repo   : $ip_repo_dir"
puts "============================================================"

# ---------------------------------------------------------------------------
# 1.  Open or create the Vivado project
# ---------------------------------------------------------------------------
set proj_file "$proj_dir/ouroboros.xpr"

# Regenerate the project on each run so stale BoardPart metadata from a
# previous GUI session cannot break the batch flow.
puts "Creating fresh project: $proj_file"
file mkdir $proj_dir
create_project ouroboros $proj_dir -part xc7z020clg484-1 -force
set_property simulator_language Mixed [current_project]

set_property target_language Verilog [current_project]

# ---------------------------------------------------------------------------
# 2.  Add RTL sources
# ---------------------------------------------------------------------------
set rtl_files [list \
    "$repo_root/fixed_point_pkg.sv" \
    "$repo_root/bram_sdp.sv"        \
    "$repo_root/bram_tdp.sv"        \
    "$repo_root/sync_fifo.sv"       \
    "$repo_root/format_conv.sv"     \
    "$repo_root/fp_mult_sat.sv"     \
    "$repo_root/exp_lut.sv"         \
    "$repo_root/softplus_lut.sv"    \
    "$repo_root/discretize_unit.sv" \
    "$repo_root/recurrence_unit.sv" \
    "$repo_root/output_unit.sv"     \
    "$repo_root/ssm_datapath.sv"    \
    "$repo_root/ssm_control.sv"     \
    "$repo_root/ssm_top.sv"         \
    "$repo_root/ssm_axi_wrapper.sv" \
]

# Add only files that actually exist
foreach f $rtl_files {
    if {[file exists $f]} {
        add_files -norecurse $f
        set added_file [get_files -quiet $f]
        if {$added_file ne ""} {
            set_property file_type SystemVerilog $added_file
        }
    } else {
        puts "WARNING: RTL source not found, skipping: $f"
    }
}

# Add LUT hex initialisation files (referenced by exp_lut.sv / softplus_lut.sv)
foreach hex_file [glob -nocomplain "$repo_root/*.hex"] {
    add_files -norecurse $hex_file
    set_property file_type {Memory Initialization Files} [get_files $hex_file]
}

# ---------------------------------------------------------------------------
# 3.  Add XDC constraints
# ---------------------------------------------------------------------------
set xdc_file "$repo_root/constraints/numato_styx.xdc"
if {[file exists $xdc_file]} {
    add_files -fileset constrs_1 -norecurse $xdc_file
} else {
    puts "WARNING: XDC file not found: $xdc_file"
}

# ---------------------------------------------------------------------------
# 4.  Package ssm_axi_wrapper as a local IP
#
#     Vivado's block design engine cannot use an RTL module reference
#     unless it is packaged as an IP with correct bus interface metadata.
#     We create a minimal IP package in $ip_repo_dir/ssm_axi_ip so that
#     Vivado knows the AXI-Lite slave interface and address space.
# ---------------------------------------------------------------------------
set ip_name      "ssm_axi_wrapper"
set ip_ver       "1.0"
set ip_lib       "user"
set ip_vendor    "ouroboros"
set ip_dest      "$ip_repo_dir/${ip_name}_v${ip_ver}"

puts "\nPackaging ssm_axi_wrapper as local IP in: $ip_dest"
file mkdir $ip_dest

# --- Create a temporary in-memory project for packaging -----------------------
set pack_proj_dir "$ip_dest/pack_proj"
file mkdir $pack_proj_dir

create_project -in_memory -part xc7z020clg484-1
set_property target_language Verilog [current_project]

# Add wrapper + its dependencies to the packaging project
foreach f $rtl_files {
    if {[file exists $f]} { add_files -norecurse $f }
}
foreach hex_file [glob -nocomplain "$repo_root/*.hex"] {
    add_files -norecurse $hex_file
    set_property file_type {Memory Initialization Files} [get_files $hex_file]
}

set_property top ssm_axi_wrapper [current_fileset]
update_compile_order -fileset sources_1

# Package the IP
ipx::package_project \
    -root_dir       $ip_dest   \
    -vendor         $ip_vendor \
    -library        $ip_lib    \
    -taxonomy       /UserIP    \
    -import_files   true       \
    -set_current    false

set ip_core [ipx::open_core "$ip_dest/component.xml"]

set s_axi_busif [ipx::get_bus_interfaces S_AXI -of_objects $ip_core]
if {$s_axi_busif ne ""} {
    set_property abstraction_type_vlnv \
        xilinx.com:interface:aximm_rtl:1.0 $s_axi_busif
    set_property bus_type_vlnv \
        xilinx.com:interface:aximm:1.0     $s_axi_busif
    set_property interface_mode slave      $s_axi_busif
}

# ---- Associate clock to the AXI interface ------------------------------------
set clk_busif [ipx::get_bus_interfaces S_AXI_ACLK -of_objects $ip_core]
if {$clk_busif eq ""} {
    set clk_busif [ipx::add_bus_interface S_AXI_ACLK $ip_core]
    set_property abstraction_type_vlnv xilinx.com:signal:clock_rtl:1.0 $clk_busif
    set_property bus_type_vlnv         xilinx.com:signal:clock:1.0     $clk_busif
    set_property interface_mode        slave                           $clk_busif
    ipx::add_port_map CLK $clk_busif
    set_property physical_name S_AXI_ACLK [ipx::get_port_maps CLK -of_objects $clk_busif]
}

set assoc_busif_param [ipx::get_bus_parameters ASSOCIATED_BUSIF -of_objects $clk_busif]
if {$assoc_busif_param eq ""} {
    set assoc_busif_param [ipx::add_bus_parameter ASSOCIATED_BUSIF $clk_busif]
    set_property value_resolve_type user $assoc_busif_param
}
set_property value S_AXI $assoc_busif_param

# ---- Memory map (address space) ----------------------------------------------
set addr_block [ipx::add_address_block reg0 \
    [ipx::add_memory_map S_AXI $ip_core]]
set_property base_address  0            $addr_block
set_property range         32           $addr_block   ;# 32 bytes = 0x00..0x1F
set_property range_resolve_type         immediate $addr_block
set_property width         32           $addr_block

# ---- Finalise the core -------------------------------------------------------
set_property vendor_display_name "Ouroboros SSM AXI Wrapper" $ip_core
set_property description \
    "AXI4-Lite slave wrapper for the Ouroboros State Space Model accelerator core." \
    $ip_core
set_property core_revision 1 $ip_core
ipx::create_xgui_files $ip_core
ipx::update_checksums   $ip_core
ipx::save_core          $ip_core
ipx::unload_core        "$ip_dest/component.xml"

# Close the temporary packaging project and return to the main project
close_project

puts "IP packaging complete: $ip_dest/component.xml"

# ---------------------------------------------------------------------------
# 5.  Register the IP repository with the main project
# ---------------------------------------------------------------------------
if {[current_project -quiet] eq ""} {
    open_project $proj_file
}
set_property ip_repo_paths $ip_repo_dir [current_project]
update_ip_catalog -rebuild

# ---------------------------------------------------------------------------
# 6.  Create the block design
# ---------------------------------------------------------------------------
set bd_name "ouroboros_system"

# Remove existing BD if present (re-run idempotent)
if {[get_bd_designs -quiet $bd_name] ne ""} {
    remove_bd_design [get_bd_designs $bd_name]
}
create_bd_design $bd_name
current_bd_design $bd_name

# ---- 6a. Zynq PS7 -----------------------------------------------------------
puts "\nAdding Zynq PS7..."
set ps [create_bd_cell -type ip \
    -vlnv xilinx.com:ip:processing_system7:5.5 processing_system7_0]

# DDR3 configuration for Numato Styx (512 MB Micron MT41K256M16).
# Adjust DDR_PARTNO and timing delays to match your exact DRAM part/trace delays.
set_property -dict [list \
    CONFIG.PCW_UIPARAM_DDR_PARTNO                "MT41K256M16 RE-125"  \
    CONFIG.PCW_UIPARAM_DDR_MEMORY_TYPE           "DDR 3"               \
    CONFIG.PCW_UIPARAM_DDR_BUS_WIDTH             "16 Bit"              \
    CONFIG.PCW_UIPARAM_DDR_TRAIN_WRITE_LEVEL     "1"                   \
    CONFIG.PCW_UIPARAM_DDR_TRAIN_READ_GATE       "1"                   \
    CONFIG.PCW_UIPARAM_DDR_TRAIN_DATA_EYE        "1"                   \
    CONFIG.PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_0   "0.048"               \
    CONFIG.PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_1   "0.050"               \
    CONFIG.PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_2   "0.074"               \
    CONFIG.PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_3   "0.057"               \
] $ps

# UART1 — EMIO to PL pins T21/T22.
# This matches the proven hello-test design: FT2232H Channel B on the Styx
# reaches the Zynq only through PL pins, not PS MIO.
set_property -dict [list \
    CONFIG.PCW_UART0_PERIPHERAL_ENABLE  "0"        \
    CONFIG.PCW_UART1_PERIPHERAL_ENABLE  "1"        \
    CONFIG.PCW_UART1_UART1_IO           "EMIO"     \
    CONFIG.PCW_UART1_BAUD_RATE          "921600"   \
] $ps

# SDIO0 — MIO 40..45, card-detect on MIO 47
set_property -dict [list \
    CONFIG.PCW_SD0_PERIPHERAL_ENABLE    "1"            \
    CONFIG.PCW_SD0_SD0_IO               "MIO 40 .. 45" \
    CONFIG.PCW_SD0_GRP_CD_ENABLE        "1"            \
    CONFIG.PCW_SD0_GRP_CD_IO            "MIO 47"       \
] $ps

# M_AXI_GP0 — 32-bit AXI master to PL fabric
set_property -dict [list \
    CONFIG.PCW_USE_M_AXI_GP0             "1"   \
    CONFIG.PCW_M_AXI_GP0_THREAD_ID_WIDTH "12"  \
] $ps

# Fabric clock: 100 MHz on FCLK_CLK0, synchronous reset on FCLK_RESET0_N
set_property -dict [list \
    CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ  "100" \
    CONFIG.PCW_EN_CLK0_PORT              "1"   \
    CONFIG.PCW_EN_RST0_PORT              "1"   \
] $ps

# Expose DDR and FIXED_IO as top-level ports (board physical pins)
apply_bd_automation \
    -rule xilinx.com:bd_rule:processing_system7 \
    -config {make_external "FIXED_IO, DDR" \
             Master "Disable"              \
             Slave  "Disable"}             \
    [get_bd_cells processing_system7_0]

# Expose the PS UART1 EMIO interface as top-level ports so the XDC can bind
# them to the known-good FTDI pins (T21/T22).
make_bd_intf_pins_external [get_bd_intf_pins processing_system7_0/UART_1]
set ext_intf [get_bd_intf_ports -quiet UART_1_0]
if {[llength $ext_intf] > 0} {
    set_property name UART_1 $ext_intf
}

# ---- 6b. ssm_axi_wrapper IP -------------------------------------------------
puts "\nAdding ssm_axi_wrapper IP..."
set ssm [create_bd_cell -type ip \
    -vlnv ${ip_vendor}:${ip_lib}:${ip_name}:${ip_ver} \
    ssm_axi_wrapper_0]

# ---- 6c. AXI Interconnect (1 master, 1 slave) --------------------------------
puts "\nAdding AXI Interconnect..."
set ic [create_bd_cell -type ip \
    -vlnv xilinx.com:ip:axi_interconnect:2.1 axi_interconnect_0]
set_property -dict [list \
    CONFIG.NUM_SI "1" \
    CONFIG.NUM_MI "1" \
] $ic

# ---- 6d. Connect clocks and resets ------------------------------------------
puts "\nConnecting clocks and resets..."

set fclk  [get_bd_pins processing_system7_0/FCLK_CLK0]
set frst_n [get_bd_pins processing_system7_0/FCLK_RESET0_N]

# Interconnect clocks
connect_bd_net $fclk   [get_bd_pins processing_system7_0/M_AXI_GP0_ACLK]
connect_bd_net $fclk   [get_bd_pins axi_interconnect_0/ACLK]
connect_bd_net $fclk   [get_bd_pins axi_interconnect_0/S00_ACLK]
connect_bd_net $fclk   [get_bd_pins axi_interconnect_0/M00_ACLK]
connect_bd_net $frst_n [get_bd_pins axi_interconnect_0/ARESETN]
connect_bd_net $frst_n [get_bd_pins axi_interconnect_0/S00_ARESETN]
connect_bd_net $frst_n [get_bd_pins axi_interconnect_0/M00_ARESETN]

# SSM wrapper clock and reset
connect_bd_net $fclk   [get_bd_pins ssm_axi_wrapper_0/S_AXI_ACLK]
connect_bd_net $frst_n [get_bd_pins ssm_axi_wrapper_0/S_AXI_ARESETN]

# ---- 6e. Connect AXI buses --------------------------------------------------
puts "\nConnecting AXI buses..."

# PS GP0 master → interconnect slave port
connect_bd_intf_net \
    [get_bd_intf_pins processing_system7_0/M_AXI_GP0] \
    [get_bd_intf_pins axi_interconnect_0/S00_AXI]

# Interconnect master port → SSM wrapper slave
connect_bd_intf_net \
    [get_bd_intf_pins axi_interconnect_0/M00_AXI] \
    [get_bd_intf_pins ssm_axi_wrapper_0/S_AXI]

# ---- 6f. Address assignment --------------------------------------------------
# SSM wrapper: 4 KB at 0x43C0_0000 (GP0 slave address space)
# The seven registers occupy only 28 bytes; 4 KB is the minimum Vivado range.
assign_bd_address \
    -offset 0x43C00000 \
    -range  0x00001000 \
    [get_bd_addr_segs ssm_axi_wrapper_0/S_AXI/reg0]

# ---- 6g. Validate and save --------------------------------------------------
puts "\nValidating block design..."
validate_bd_design
save_bd_design

puts "\nBlock design '$bd_name' validated and saved."

# ---------------------------------------------------------------------------
# 7.  Generate BD output products, HDL wrapper, and set as top
# ---------------------------------------------------------------------------
puts "\nGenerating block design output products..."
generate_target all [get_files ${bd_name}.bd]

puts "\nGenerating HDL wrapper..."

make_wrapper -files [get_files ${bd_name}.bd] -top -import

# The generated wrapper file is in the project's generated sources
set wrapper_file [glob -nocomplain \
    "$proj_dir/ouroboros.gen/sources_1/bd/${bd_name}/hdl/${bd_name}_wrapper.v"]

if {[llength $wrapper_file] == 0} {
    # Try alternative path in older Vivado versions
    set wrapper_file [glob -nocomplain \
        "$proj_dir/ouroboros.srcs/sources_1/bd/${bd_name}/hdl/${bd_name}_wrapper.v"]
}

if {[llength $wrapper_file] > 0} {
    set_property top ${bd_name}_wrapper [current_fileset]
    update_compile_order -fileset sources_1
    puts "Top module set to: ${bd_name}_wrapper"
} else {
    puts "WARNING: Could not locate generated wrapper file."
    puts "  Manually set the top module to '${bd_name}_wrapper' in Vivado."
}

# ---------------------------------------------------------------------------
# 8.  Next steps
# ---------------------------------------------------------------------------
puts ""
puts "============================================================"
puts "Block design generation complete!"
puts ""
puts "Next steps:"
puts "  1. Review the block design in Vivado GUI:"
puts "       Open Project → click 'ouroboros_system' in Sources"
puts ""
puts "  2. Verify DDR3 timing for your exact DRAM part:"
puts "       Double-click PS7 IP → DDR Configuration tab"
puts ""
puts "  3. Confirm UART1 EMIO FTDI routing (T21/T22) and SDIO0 MIO"
puts "       assignments match your board revision."
puts ""
puts "  4. Hardware build will now run automatically:"
puts "       Synthesis → Implementation → Generate Bitstream → Export .xsa"
puts ""
puts "  5. Output:"
puts "       vivado_proj/ouroboros.xsa"
puts ""
puts "  6. Then open in Vitis to create/update the bare-metal platform project."
puts "============================================================"

# ---------------------------------------------------------------------------
# Automated synthesis + bitstream generation + XSA export
# ---------------------------------------------------------------------------
launch_runs synth_1 -jobs 8
wait_on_run synth_1
launch_runs impl_1 -to_step write_bitstream -jobs 8
wait_on_run impl_1
write_hw_platform -fixed -include_bit -force \
    "$proj_dir/ouroboros.xsa"
puts "Hardware platform exported to: $proj_dir/ouroboros.xsa"
