`timescale 1ns/1ps
import fixed_point_pkg::*;

module discretize_unit_formal;

    (* gclk *) logic clk;

    logic rst_n = 1'b0;
    logic start = 1'b0;
    logic launched = 1'b0;
    logic [4:0] age = '0;

    (* anyconst *) logic signed [15:0] delta_raw;
    (* anyconst *) logic signed [15:0] a_param_q412;
    (* anyconst *) logic signed [15:0] b_param_q412;

    logic signed [15:0] a_bar;
    logic signed [15:0] b_bar;
    logic done;

    logic signed [15:0] expected_delta;
    logic signed [15:0] expected_a_delta;
    logic signed [15:0] expected_a_bar;
    logic signed [15:0] expected_b_bar;
    logic [7:0] expected_sp_addr;
    logic [7:0] expected_exp_addr;
    logic [15:0] ref_sp_out;
    logic [15:0] ref_exp_out;

    discretize_unit dut (
        .clk       (clk),
        .rst_n     (rst_n),
        .start     (start),
        .delta_raw (delta_raw),
        .A_param   (a_param_q412),
        .B_param   (b_param_q412),
        .A_bar     (a_bar),
        .B_bar     (b_bar),
        .done      (done)
    );

    softplus_lut ref_softplus (
        .clk      (clk),
        .addr     (expected_sp_addr),
        .data_out (ref_sp_out)
    );

    exp_lut ref_exp (
        .clk      (clk),
        .addr     (expected_exp_addr),
        .data_out (ref_exp_out)
    );

    function automatic logic [7:0] softplus_addr_ref(input logic signed [15:0] value);
        softplus_addr_ref = ((16'($unsigned(value)) + 16'd32768) & 16'hFFFF) >> 8;
    endfunction

    function automatic logic [7:0] exp_addr_ref(input logic signed [15:0] value);
        exp_addr_ref = (((16'($unsigned(value)) + 16'd32768) & 16'hFFFF) >> 7) & 8'hFF;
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

    always_comb begin
        expected_sp_addr  = softplus_addr_ref(delta_raw);
        expected_delta    = $signed(ref_sp_out);
        expected_a_delta  = sat_q412_32($signed(a_param_q412) * $signed(ref_sp_out));
        expected_exp_addr = exp_addr_ref(expected_a_delta);
        expected_a_bar    = $signed(ref_exp_out);
        expected_b_bar    = sat_q412_32($signed(ref_sp_out) * $signed(b_param_q412));
    end

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            rst_n     <= 1'b1;
            start     <= 1'b0;
            launched  <= 1'b0;
            age       <= '0;
        end else begin
            if (!launched) begin
                start    <= 1'b1;
                launched <= 1'b1;
            end else begin
                start <= 1'b0;
            end

            if (start) begin
                age <= 5'd1;
            end else if (age != '0 && !done) begin
                age <= age + 1'b1;
            end
        end
    end

    always_ff @(posedge clk) begin
        if (rst_n && launched) begin
            if (age > 5'd0 && age < 5'd10) begin
                assert(!done);
            end

            if (done) begin
                assert(age == 5'd10);
                assert(a_bar == expected_a_bar);
                assert(b_bar == expected_b_bar);
            end

            if (age > 5'd10) begin
                assert(done);
            end

            if ($past(done)) begin
                assert(!done);
            end
        end
    end

    always_ff @(posedge clk) begin
        cover(done);
    end

endmodule
