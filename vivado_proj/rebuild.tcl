# Vivado rebuild script - clean synthesis and implementation
# Usage: vivado -mode batch -source rebuild.tcl

set project_dir "G:/Ouroboros2/vivado_proj"
set project_name "ouroboros"

puts "Opening Vivado project..."
open_project "$project_dir/${project_name}.xpr"

# Update IP before synthesis to ensure latest sources are used
puts "Updating IP..."
update_ip -quiet

# Reset and run synthesis
puts "Resetting synthesis runs..."
reset_run synth_1

puts "Launching synthesis..."
launch_runs synth_1 -jobs 4
wait_on_run synth_1

# Check synthesis status
set synth_status [get_property PROGRESS [get_runs synth_1]]
puts "Synthesis status: $synth_status"

if {[get_property STATUS [get_runs synth_1]] != "synth_design Complete!"} {
    puts "ERROR: Synthesis failed!"
    exit 1
}

puts "Synthesis completed successfully!"

# Reset and run implementation
puts "Resetting implementation runs..."
reset_run impl_1

puts "Launching implementation..."
launch_runs impl_1 -jobs 4
wait_on_run impl_1

# Check implementation status
if {[get_property STATUS [get_runs impl_1]] != "route_design Complete!"} {
    puts "ERROR: Implementation failed!"
    exit 1
}

puts "Implementation completed successfully!"

# Generate bitstream
puts "Generating bitstream..."
open_run impl_1
write_bitstream -force "$project_dir/${project_name}.bit"

puts "Bitstream generation completed!"
puts "Output: $project_dir/${project_name}.bit"

# Also export hardware for Vitis
puts "Exporting hardware to XSA..."
write_hw_platform -force "$project_dir/${project_name}.xsa"

puts "DONE! Full rebuild completed successfully."
exit 0
