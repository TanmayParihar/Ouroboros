// fp_mult_sat.sv
// Fixed-point multiplier: Q4.12 * Q4.12 → Q4.12 with saturation.
// 1 pipeline stage: multiply (comb) → saturate & register (FF).
// Infers DSP48E1 on Xilinx when both operands are signed 16-bit.

`timescale 1ns/1ps
import fixed_point_pkg::*;

module fp_mult_sat (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        valid_in,
    input  logic signed [15:0] a,        // Q4.12
    input  logic signed [15:0] b,        // Q4.12
    output logic signed [15:0] result,   // Q4.12, saturated
    output logic               valid_out,
    output logic               overflow
);

    // Stage 1: full 32-bit product in Q8.24 (combinational)
    logic signed [31:0] product_wide;
    assign product_wide = $signed(a) * $signed(b);

    // Stage 2: saturate to Q4.12, register outputs
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            result    <= '0;
            valid_out <= 1'b0;
            overflow  <= 1'b0;
        end else begin
            valid_out <= valid_in;
            // Guard check: bits[31:27] must all equal for no overflow
            if (product_wide[31:27] == 5'b00000 || product_wide[31:27] == 5'b11111) begin
                result   <= product_wide[27:12];
                overflow <= 1'b0;
            end else if (product_wide[31] == 1'b0) begin
                result   <= 16'h7FFF;  // positive overflow
                overflow <= 1'b1;
            end else begin
                result   <= 16'h8000;  // negative overflow
                overflow <= 1'b1;
            end
        end
    end

endmodule
