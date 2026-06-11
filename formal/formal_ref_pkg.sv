// formal_ref_pkg.sv
// Shared exact fixed-point helper functions for formal harnesses.

`timescale 1ns/1ps
import fixed_point_pkg::*;
import formal_lut_pkg::*;

package formal_ref_pkg;

    function automatic logic signed [15:0] q214_to_q412_ref(input logic signed [15:0] value);
        q214_to_q412_ref = value >>> 2;
    endfunction

    function automatic logic [7:0] softplus_addr_ref(input logic signed [15:0] delta_raw);
        softplus_addr_ref = ((16'($unsigned(delta_raw)) + 16'd32768) & 16'hFFFF) >> 8;
    endfunction

    function automatic logic [7:0] exp_addr_ref(input logic signed [15:0] a_delta_q412);
        exp_addr_ref = (((16'($unsigned(a_delta_q412)) + 16'd32768) & 16'hFFFF) >> 7) & 8'hFF;
    endfunction

    function automatic logic signed [15:0] sat_q412_32(input logic signed [31:0] value);
        if (value[31:27] == 5'b00000 || value[31:27] == 5'b11111) begin
            sat_q412_32 = value[27:12];
        end else if (value[31] == 1'b0) begin
            sat_q412_32 = 16'h7FFF;
        end else begin
            sat_q412_32 = 16'h8000;
        end
    endfunction

    function automatic logic signed [15:0] sat_q412_33(input logic signed [32:0] value);
        if (value[32:27] == 6'b000000 || value[32:27] == 6'b111111) begin
            sat_q412_33 = value[27:12];
        end else if (value[32] == 1'b0) begin
            sat_q412_33 = 16'h7FFF;
        end else begin
            sat_q412_33 = 16'h8000;
        end
    endfunction

    function automatic logic signed [15:0] sat_q412_40(input logic signed [39:0] value);
        if (value[39:27] == 13'h0000 || value[39:27] == 13'h1FFF) begin
            sat_q412_40 = value[27:12];
        end else if (value[39] == 1'b0) begin
            sat_q412_40 = 16'h7FFF;
        end else begin
            sat_q412_40 = 16'h8000;
        end
    endfunction

    function automatic logic signed [15:0] delta_ref(input logic signed [15:0] delta_raw);
        delta_ref = softplus_lookup(softplus_addr_ref(delta_raw));
    endfunction

    function automatic logic signed [15:0] a_delta_ref(
        input logic signed [15:0] delta_raw,
        input logic signed [15:0] a_param_q412
    );
        logic signed [15:0] delta_q412;
        begin
            delta_q412 = delta_ref(delta_raw);
            a_delta_ref = sat_q412_32($signed(a_param_q412) * $signed(delta_q412));
        end
    endfunction

    function automatic logic signed [15:0] a_bar_ref(
        input logic signed [15:0] delta_raw,
        input logic signed [15:0] a_param_q412
    );
        a_bar_ref = exp_lookup(exp_addr_ref(a_delta_ref(delta_raw, a_param_q412)));
    endfunction

    function automatic logic signed [15:0] b_bar_ref(
        input logic signed [15:0] delta_raw,
        input logic signed [15:0] b_param_q412
    );
        logic signed [15:0] delta_q412;
        begin
            delta_q412 = delta_ref(delta_raw);
            b_bar_ref = sat_q412_32($signed(delta_q412) * $signed(b_param_q412));
        end
    endfunction

    function automatic logic signed [15:0] recurrence_word_ref(
        input logic signed [15:0] h_old,
        input logic signed [15:0] x_t,
        input logic signed [15:0] a_bar_q412,
        input logic signed [15:0] b_bar_q412
    );
        logic signed [31:0] ah_wide;
        logic signed [31:0] bx_wide;
        logic signed [32:0] sum_wide;
        begin
            ah_wide = $signed(a_bar_q412) * $signed(h_old);
            bx_wide = $signed(b_bar_q412) * $signed(x_t);
            sum_wide = {ah_wide[31], ah_wide} + {bx_wide[31], bx_wide};
            recurrence_word_ref = sat_q412_33(sum_wide);
        end
    endfunction

endpackage
