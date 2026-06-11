// format_conv.sv
// Purely combinational: converts 32-bit Q8.24 to 16-bit Q4.12 with saturation.
// Used throughout the Ouroboros SSM datapath after every multiplication.

`timescale 1ns/1ps
import fixed_point_pkg::*;

module format_conv (
    input  logic signed [31:0] data_in,   // Q8.24 input
    output logic signed [15:0] data_out,  // Q4.12 output (saturated)
    output logic               overflow   // 1 = saturation occurred
);

    always_comb begin
        // Guard bits [31:28] must all equal bit[27] for no overflow
        // Equivalent: bits [31:27] must be all-0 or all-1
        if (data_in[31:27] == 5'b00000 || data_in[31:27] == 5'b11111) begin
            data_out = data_in[27:12];
            overflow = 1'b0;
        end else if (data_in[31] == 1'b0) begin
            // Positive overflow
            data_out = 16'h7FFF;
            overflow = 1'b1;
        end else begin
            // Negative overflow
            data_out = 16'h8000;
            overflow = 1'b1;
        end
    end

endmodule
