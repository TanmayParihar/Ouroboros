// fixed_point_pkg.sv
// Shared types, parameters, and helper functions for Ouroboros SSM core.
// Target: Xilinx Zynq-7020 (xc7z020clg484-1)
//
// Fixed-point formats used:
//   Q4.12  : 1 sign + 3 integer + 12 fractional  range [-8, +7.999]  res 1/4096
//   Q2.14  : 1 sign + 1 integer + 14 fractional  range [-2, +1.999]  res 1/16384
//   Q8.24  : 1 sign + 7 integer + 24 fractional  (intermediate only, after 16x16 multiply)

package fixed_point_pkg;

    // -------------------------------------------------------------------------
    // Global parameters
    // -------------------------------------------------------------------------
    parameter int N               = 16;   // State dimension
    parameter int D               = 1;    // Input/output dimension per channel
    parameter int DATA_WIDTH      = 16;
    parameter int FRAC_BITS_Q412  = 12;
    parameter int FRAC_BITS_Q214  = 14;
    parameter int WIDE_WIDTH      = 32;
    parameter int WIDE_FRAC_Q824  = 24;
    parameter int SEQ_LEN         = 196;  // 14x14 image patches
    parameter int PARAM_ADDR_WIDTH = $clog2(N);   // 4
    parameter int SEQ_ADDR_WIDTH   = $clog2(SEQ_LEN); // 8

    // -------------------------------------------------------------------------
    // Type definitions
    // -------------------------------------------------------------------------
    typedef logic signed [15:0] q412_t;  // Q4.12
    typedef logic signed [15:0] q214_t;  // Q2.14
    typedef logic signed [31:0] wide_t;  // Q8.24

    // -------------------------------------------------------------------------
    // Function: saturate_to_q412
    //   Input : 32-bit Q8.24 value
    //   Output: 16-bit Q4.12, saturated
    //
    //   Extracts bits[27:12] as the Q4.12 result.
    //   Guard bits[31:28] must all equal bit[27] (sign extension).
    //   If not: saturate to +7.999 (16'h7FFF) or -8.0 (16'h8000).
    // -------------------------------------------------------------------------
    function automatic q412_t saturate_to_q412(input wide_t value);
        logic guard_ok;
        // All 5 bits [31:27] must be identical for no overflow
        guard_ok = (value[31:27] == 5'b00000) || (value[31:27] == 5'b11111);
        if (guard_ok) begin
            saturate_to_q412 = value[27:12];
        end else if (value[31] == 1'b0) begin
            saturate_to_q412 = 16'h7FFF;  // positive overflow
        end else begin
            saturate_to_q412 = 16'h8000;  // negative overflow
        end
    endfunction

    // -------------------------------------------------------------------------
    // Function: q214_to_q412
    //   Arithmetic right shift by 2.
    //   Q2.14 → Q4.12: gains 2 integer bits, loses 2 fractional LSBs.
    // -------------------------------------------------------------------------
    function automatic q412_t q214_to_q412(input q214_t value);
        q214_to_q412 = value >>> 2;
    endfunction

    // -------------------------------------------------------------------------
    // Function: fp_multiply
    //   Signed 16x16 → 32-bit product in Q8.24.
    //   Result = sign_ext(a) * sign_ext(b)
    // -------------------------------------------------------------------------
    function automatic wide_t fp_multiply(input q412_t a, input q412_t b);
        fp_multiply = $signed(a) * $signed(b);
    endfunction

endpackage
