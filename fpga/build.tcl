# Target FPGA and output directory
set part xc7a100tcsg324-1
set top arty_top
set build_dir build

file mkdir $build_dir

# Read Mockingbird RTL and FPGA wrapper
read_verilog [glob ../src/*.v]
read_verilog arty_top.v

# Read board constraints
read_xdc arty.xdc

# Synthesis
synth_design -top $top -part $part

# Verify the generated clock was recognized
if {[llength [get_clocks -quiet clk50]] != 1} {
    error "50 MHz generated clock constraint not found"
}

# Physical implementation
opt_design
place_design
route_design

# Verification reports
report_clocks -file $build_dir/clocks.rpt

report_utilization -file $build_dir/utilization.rpt

report_timing_summary -report_unconstrained -file $build_dir/timing_summary.rpt

check_timing -verbose -file $build_dir/check_timing.rpt

report_io -file $build_dir/io.rpt

report_drc -file $build_dir/drc.rpt

# Generate FPGA bitstream
write_bitstream -force $build_dir/arty_top.bit