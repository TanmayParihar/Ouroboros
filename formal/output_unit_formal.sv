`timescale 1ns/1ps
import fixed_point_pkg::*;

module output_unit_formal;

    (* gclk *) logic clk;

    logic rst_n = 1'b0;
    logic start = 1'b0;
    logic launched = 1'b0;
    logic f_past_valid = 1'b0;
    logic [8:0] age = '0;

    (* anyconst *) logic signed [15:0] init_h_00;
    (* anyconst *) logic signed [15:0] init_h_01;
    (* anyconst *) logic signed [15:0] init_h_02;
    (* anyconst *) logic signed [15:0] init_h_03;
    (* anyconst *) logic signed [15:0] init_h_04;
    (* anyconst *) logic signed [15:0] init_h_05;
    (* anyconst *) logic signed [15:0] init_h_06;
    (* anyconst *) logic signed [15:0] init_h_07;
    (* anyconst *) logic signed [15:0] init_h_08;
    (* anyconst *) logic signed [15:0] init_h_09;
    (* anyconst *) logic signed [15:0] init_h_10;
    (* anyconst *) logic signed [15:0] init_h_11;
    (* anyconst *) logic signed [15:0] init_h_12;
    (* anyconst *) logic signed [15:0] init_h_13;
    (* anyconst *) logic signed [15:0] init_h_14;
    (* anyconst *) logic signed [15:0] init_h_15;

    (* anyconst *) logic signed [15:0] init_c_00;
    (* anyconst *) logic signed [15:0] init_c_01;
    (* anyconst *) logic signed [15:0] init_c_02;
    (* anyconst *) logic signed [15:0] init_c_03;
    (* anyconst *) logic signed [15:0] init_c_04;
    (* anyconst *) logic signed [15:0] init_c_05;
    (* anyconst *) logic signed [15:0] init_c_06;
    (* anyconst *) logic signed [15:0] init_c_07;
    (* anyconst *) logic signed [15:0] init_c_08;
    (* anyconst *) logic signed [15:0] init_c_09;
    (* anyconst *) logic signed [15:0] init_c_10;
    (* anyconst *) logic signed [15:0] init_c_11;
    (* anyconst *) logic signed [15:0] init_c_12;
    (* anyconst *) logic signed [15:0] init_c_13;
    (* anyconst *) logic signed [15:0] init_c_14;
    (* anyconst *) logic signed [15:0] init_c_15;

    logic [3:0] h_addr;
    logic h_rd_en;
    logic signed [15:0] h_data;
    logic [3:0] c_addr;
    logic c_rd_en;
    logic signed [15:0] c_data;
    logic signed [15:0] y_out;
    logic y_valid;
    logic done;

    logic signed [39:0] expected_accum;
    logic signed [15:0] expected_y;

    output_unit dut (
        .clk     (clk),
        .rst_n   (rst_n),
        .start   (start),
        .h_addr  (h_addr),
        .h_rd_en (h_rd_en),
        .h_data  (h_data),
        .c_addr  (c_addr),
        .c_rd_en (c_rd_en),
        .c_data  (c_data),
        .y_out   (y_out),
        .y_valid (y_valid),
        .done    (done)
    );

    function automatic logic signed [15:0] sat_q412_40(input logic signed [39:0] value);
        if (value[39:27] == 13'h0000 || value[39:27] == 13'h1FFF) begin
            sat_q412_40 = value[27:12];
        end else if (value[39] == 1'b0) begin
            sat_q412_40 = 16'h7FFF;
        end else begin
            sat_q412_40 = 16'h8000;
        end
    endfunction

    function automatic logic signed [15:0] init_h_word(input logic [3:0] addr);
        begin
            case (addr)
                4'd0:  init_h_word = init_h_00;
                4'd1:  init_h_word = init_h_01;
                4'd2:  init_h_word = init_h_02;
                4'd3:  init_h_word = init_h_03;
                4'd4:  init_h_word = init_h_04;
                4'd5:  init_h_word = init_h_05;
                4'd6:  init_h_word = init_h_06;
                4'd7:  init_h_word = init_h_07;
                4'd8:  init_h_word = init_h_08;
                4'd9:  init_h_word = init_h_09;
                4'd10: init_h_word = init_h_10;
                4'd11: init_h_word = init_h_11;
                4'd12: init_h_word = init_h_12;
                4'd13: init_h_word = init_h_13;
                4'd14: init_h_word = init_h_14;
                default: init_h_word = init_h_15;
            endcase
        end
    endfunction

    function automatic logic signed [15:0] init_c_word(input logic [3:0] addr);
        begin
            case (addr)
                4'd0:  init_c_word = init_c_00;
                4'd1:  init_c_word = init_c_01;
                4'd2:  init_c_word = init_c_02;
                4'd3:  init_c_word = init_c_03;
                4'd4:  init_c_word = init_c_04;
                4'd5:  init_c_word = init_c_05;
                4'd6:  init_c_word = init_c_06;
                4'd7:  init_c_word = init_c_07;
                4'd8:  init_c_word = init_c_08;
                4'd9:  init_c_word = init_c_09;
                4'd10: init_c_word = init_c_10;
                4'd11: init_c_word = init_c_11;
                4'd12: init_c_word = init_c_12;
                4'd13: init_c_word = init_c_13;
                4'd14: init_c_word = init_c_14;
                default: init_c_word = init_c_15;
            endcase
        end
    endfunction

    always_comb begin
        expected_accum =
            $signed(init_c_00) * $signed(init_h_00) +
            $signed(init_c_01) * $signed(init_h_01) +
            $signed(init_c_02) * $signed(init_h_02) +
            $signed(init_c_03) * $signed(init_h_03) +
            $signed(init_c_04) * $signed(init_h_04) +
            $signed(init_c_05) * $signed(init_h_05) +
            $signed(init_c_06) * $signed(init_h_06) +
            $signed(init_c_07) * $signed(init_h_07) +
            $signed(init_c_08) * $signed(init_h_08) +
            $signed(init_c_09) * $signed(init_h_09) +
            $signed(init_c_10) * $signed(init_h_10) +
            $signed(init_c_11) * $signed(init_h_11) +
            $signed(init_c_12) * $signed(init_h_12) +
            $signed(init_c_13) * $signed(init_h_13) +
            $signed(init_c_14) * $signed(init_h_14) +
            $signed(init_c_15) * $signed(init_h_15);
        expected_y = sat_q412_40(expected_accum);
    end

    always_ff @(posedge clk) begin
        f_past_valid <= 1'b1;

        if (!rst_n) begin
            rst_n    <= 1'b1;
            start    <= 1'b0;
            launched <= 1'b0;
            age      <= '0;
            h_data   <= '0;
            c_data   <= '0;
        end else begin
            if (!launched) begin
                start    <= 1'b1;
                launched <= 1'b1;
            end else begin
                start <= 1'b0;
            end

            if (start) begin
                age <= 9'd1;
            end else if (done) begin
                age <= '0;
            end else if (age != '0) begin
                age <= age + 1'b1;
            end

            if (h_rd_en) begin
                h_data <= init_h_word(h_addr);
            end
            if (c_rd_en) begin
                c_data <= init_c_word(c_addr);
            end
        end
    end

    always_ff @(posedge clk) begin
        if (rst_n && launched) begin
            if (h_rd_en) begin
                assert(c_rd_en);
                assert(h_addr == c_addr);
            end

            if (c_rd_en) begin
                assert(h_rd_en);
                assert(h_addr == c_addr);
            end

            if (age != '0 && !done) begin
                assert(age <= 9'd200);
            end

            if (done) begin
                assert(y_valid);
                assert(y_out == expected_y);
            end

            if (y_valid) begin
                assert(done);
            end

            if (f_past_valid && $past(done)) begin
                assert(!done);
                assert(!y_valid);
            end
        end
    end

    always_ff @(posedge clk) begin
        cover(done);
    end

endmodule
