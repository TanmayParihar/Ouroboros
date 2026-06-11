`timescale 1ns/1ps
import fixed_point_pkg::*;

module recurrence_unit_formal;

<<<<<<< HEAD
=======
    localparam int DONE_BOUND = 400;

>>>>>>> ee8b039 (SW+HW)
    (* gclk *) logic clk;

    logic rst_n = 1'b0;
    logic start = 1'b0;
    logic launched = 1'b0;
    logic f_past_valid = 1'b0;
    logic [8:0] age = '0;
<<<<<<< HEAD

    (* anyconst *) logic signed [15:0] x_t;
    (* anyconst *) logic signed [15:0] a_bar_q412;
    (* anyconst *) logic signed [15:0] b_bar_q412;
=======
    logic [4:0] observed_writes = '0;

    (* anyconst *) logic signed [15:0] x_t;
>>>>>>> ee8b039 (SW+HW)

    (* anyconst *) logic signed [15:0] init_mem_00;
    (* anyconst *) logic signed [15:0] init_mem_01;
    (* anyconst *) logic signed [15:0] init_mem_02;
    (* anyconst *) logic signed [15:0] init_mem_03;
    (* anyconst *) logic signed [15:0] init_mem_04;
    (* anyconst *) logic signed [15:0] init_mem_05;
    (* anyconst *) logic signed [15:0] init_mem_06;
    (* anyconst *) logic signed [15:0] init_mem_07;
    (* anyconst *) logic signed [15:0] init_mem_08;
    (* anyconst *) logic signed [15:0] init_mem_09;
    (* anyconst *) logic signed [15:0] init_mem_10;
    (* anyconst *) logic signed [15:0] init_mem_11;
    (* anyconst *) logic signed [15:0] init_mem_12;
    (* anyconst *) logic signed [15:0] init_mem_13;
    (* anyconst *) logic signed [15:0] init_mem_14;
    (* anyconst *) logic signed [15:0] init_mem_15;

<<<<<<< HEAD
    logic [3:0] h_addr;
    logic h_rd_en;
    logic signed [15:0] h_rd_data;
    logic signed [15:0] h_wr_data;
    logic h_wr_en;
    logic done;
=======
    (* anyconst *) logic signed [15:0] a_param_00;
    (* anyconst *) logic signed [15:0] a_param_01;
    (* anyconst *) logic signed [15:0] a_param_02;
    (* anyconst *) logic signed [15:0] a_param_03;
    (* anyconst *) logic signed [15:0] a_param_04;
    (* anyconst *) logic signed [15:0] a_param_05;
    (* anyconst *) logic signed [15:0] a_param_06;
    (* anyconst *) logic signed [15:0] a_param_07;
    (* anyconst *) logic signed [15:0] a_param_08;
    (* anyconst *) logic signed [15:0] a_param_09;
    (* anyconst *) logic signed [15:0] a_param_10;
    (* anyconst *) logic signed [15:0] a_param_11;
    (* anyconst *) logic signed [15:0] a_param_12;
    (* anyconst *) logic signed [15:0] a_param_13;
    (* anyconst *) logic signed [15:0] a_param_14;
    (* anyconst *) logic signed [15:0] a_param_15;

    (* anyconst *) logic signed [15:0] b_param_00;
    (* anyconst *) logic signed [15:0] b_param_01;
    (* anyconst *) logic signed [15:0] b_param_02;
    (* anyconst *) logic signed [15:0] b_param_03;
    (* anyconst *) logic signed [15:0] b_param_04;
    (* anyconst *) logic signed [15:0] b_param_05;
    (* anyconst *) logic signed [15:0] b_param_06;
    (* anyconst *) logic signed [15:0] b_param_07;
    (* anyconst *) logic signed [15:0] b_param_08;
    (* anyconst *) logic signed [15:0] b_param_09;
    (* anyconst *) logic signed [15:0] b_param_10;
    (* anyconst *) logic signed [15:0] b_param_11;
    (* anyconst *) logic signed [15:0] b_param_12;
    (* anyconst *) logic signed [15:0] b_param_13;
    (* anyconst *) logic signed [15:0] b_param_14;
    (* anyconst *) logic signed [15:0] b_param_15;

    logic [3:0] param_addr;
    logic       param_rd_en;
    logic signed [15:0] a_param;
    logic signed [15:0] b_param;

    logic [3:0] h_addr;
    logic       h_rd_en;
    logic signed [15:0] h_rd_data;
    logic signed [15:0] h_wr_data;
    logic       h_wr_en;
    logic       done;
>>>>>>> ee8b039 (SW+HW)

    logic signed [15:0] mem_00;
    logic signed [15:0] mem_01;
    logic signed [15:0] mem_02;
    logic signed [15:0] mem_03;
    logic signed [15:0] mem_04;
    logic signed [15:0] mem_05;
    logic signed [15:0] mem_06;
    logic signed [15:0] mem_07;
    logic signed [15:0] mem_08;
    logic signed [15:0] mem_09;
    logic signed [15:0] mem_10;
    logic signed [15:0] mem_11;
    logic signed [15:0] mem_12;
    logic signed [15:0] mem_13;
    logic signed [15:0] mem_14;
    logic signed [15:0] mem_15;
<<<<<<< HEAD
    logic signed [15:0] expected_00;
    logic signed [15:0] expected_01;
    logic signed [15:0] expected_02;
    logic signed [15:0] expected_03;
    logic signed [15:0] expected_04;
    logic signed [15:0] expected_05;
    logic signed [15:0] expected_06;
    logic signed [15:0] expected_07;
    logic signed [15:0] expected_08;
    logic signed [15:0] expected_09;
    logic signed [15:0] expected_10;
    logic signed [15:0] expected_11;
    logic signed [15:0] expected_12;
    logic signed [15:0] expected_13;
    logic signed [15:0] expected_14;
    logic signed [15:0] expected_15;
    logic signed [15:0] expected_at_addr;
    logic [4:0] observed_writes = '0;
=======
>>>>>>> ee8b039 (SW+HW)

    recurrence_unit dut (
        .clk       (clk),
        .rst_n     (rst_n),
        .start     (start),
        .x_t       (x_t),
<<<<<<< HEAD
        .A_bar     (a_bar_q412),
        .B_bar     (b_bar_q412),
=======
        .param_addr(param_addr),
        .param_rd_en(param_rd_en),
        .a_param   (a_param),
        .b_param   (b_param),
>>>>>>> ee8b039 (SW+HW)
        .h_addr    (h_addr),
        .h_rd_en   (h_rd_en),
        .h_rd_data (h_rd_data),
        .h_wr_data (h_wr_data),
        .h_wr_en   (h_wr_en),
        .done      (done)
    );

    function automatic logic signed [15:0] sat_q412_33(input logic signed [32:0] value);
        if (value[32:27] == 6'b000000 || value[32:27] == 6'b111111) begin
            sat_q412_33 = value[27:12];
        end else if (value[32] == 1'b0) begin
            sat_q412_33 = 16'h7FFF;
        end else begin
            sat_q412_33 = 16'h8000;
        end
    endfunction

<<<<<<< HEAD
    function automatic logic signed [15:0] recurrence_ref_word(input logic signed [15:0] h_old);
        logic signed [31:0] ah_wide;
        logic signed [31:0] bx_wide;
        logic signed [32:0] sum_wide;
        begin
            ah_wide = $signed(a_bar_q412) * $signed(h_old);
            bx_wide = $signed(b_bar_q412) * $signed(x_t);
            sum_wide = {ah_wide[31], ah_wide} + {bx_wide[31], bx_wide};
            recurrence_ref_word = sat_q412_33(sum_wide);
        end
    endfunction

=======
>>>>>>> ee8b039 (SW+HW)
    function automatic logic signed [15:0] mem_word(input logic [3:0] addr);
        begin
            case (addr)
                4'd0:  mem_word = mem_00;
                4'd1:  mem_word = mem_01;
                4'd2:  mem_word = mem_02;
                4'd3:  mem_word = mem_03;
                4'd4:  mem_word = mem_04;
                4'd5:  mem_word = mem_05;
                4'd6:  mem_word = mem_06;
                4'd7:  mem_word = mem_07;
                4'd8:  mem_word = mem_08;
                4'd9:  mem_word = mem_09;
                4'd10: mem_word = mem_10;
                4'd11: mem_word = mem_11;
                4'd12: mem_word = mem_12;
                4'd13: mem_word = mem_13;
                4'd14: mem_word = mem_14;
                default: mem_word = mem_15;
            endcase
        end
    endfunction

<<<<<<< HEAD
    always_comb begin
        expected_00 = recurrence_ref_word(init_mem_00);
        expected_01 = recurrence_ref_word(init_mem_01);
        expected_02 = recurrence_ref_word(init_mem_02);
        expected_03 = recurrence_ref_word(init_mem_03);
        expected_04 = recurrence_ref_word(init_mem_04);
        expected_05 = recurrence_ref_word(init_mem_05);
        expected_06 = recurrence_ref_word(init_mem_06);
        expected_07 = recurrence_ref_word(init_mem_07);
        expected_08 = recurrence_ref_word(init_mem_08);
        expected_09 = recurrence_ref_word(init_mem_09);
        expected_10 = recurrence_ref_word(init_mem_10);
        expected_11 = recurrence_ref_word(init_mem_11);
        expected_12 = recurrence_ref_word(init_mem_12);
        expected_13 = recurrence_ref_word(init_mem_13);
        expected_14 = recurrence_ref_word(init_mem_14);
        expected_15 = recurrence_ref_word(init_mem_15);

        case (h_addr)
            4'd0:  expected_at_addr = expected_00;
            4'd1:  expected_at_addr = expected_01;
            4'd2:  expected_at_addr = expected_02;
            4'd3:  expected_at_addr = expected_03;
            4'd4:  expected_at_addr = expected_04;
            4'd5:  expected_at_addr = expected_05;
            4'd6:  expected_at_addr = expected_06;
            4'd7:  expected_at_addr = expected_07;
            4'd8:  expected_at_addr = expected_08;
            4'd9:  expected_at_addr = expected_09;
            4'd10: expected_at_addr = expected_10;
            4'd11: expected_at_addr = expected_11;
            4'd12: expected_at_addr = expected_12;
            4'd13: expected_at_addr = expected_13;
            4'd14: expected_at_addr = expected_14;
            default: expected_at_addr = expected_15;
        endcase
    end
=======
    function automatic logic signed [15:0] a_param_word(input logic [3:0] addr);
        begin
            case (addr)
                4'd0:  a_param_word = a_param_00;
                4'd1:  a_param_word = a_param_01;
                4'd2:  a_param_word = a_param_02;
                4'd3:  a_param_word = a_param_03;
                4'd4:  a_param_word = a_param_04;
                4'd5:  a_param_word = a_param_05;
                4'd6:  a_param_word = a_param_06;
                4'd7:  a_param_word = a_param_07;
                4'd8:  a_param_word = a_param_08;
                4'd9:  a_param_word = a_param_09;
                4'd10: a_param_word = a_param_10;
                4'd11: a_param_word = a_param_11;
                4'd12: a_param_word = a_param_12;
                4'd13: a_param_word = a_param_13;
                4'd14: a_param_word = a_param_14;
                default: a_param_word = a_param_15;
            endcase
        end
    endfunction

    function automatic logic signed [15:0] b_param_word(input logic [3:0] addr);
        begin
            case (addr)
                4'd0:  b_param_word = b_param_00;
                4'd1:  b_param_word = b_param_01;
                4'd2:  b_param_word = b_param_02;
                4'd3:  b_param_word = b_param_03;
                4'd4:  b_param_word = b_param_04;
                4'd5:  b_param_word = b_param_05;
                4'd6:  b_param_word = b_param_06;
                4'd7:  b_param_word = b_param_07;
                4'd8:  b_param_word = b_param_08;
                4'd9:  b_param_word = b_param_09;
                4'd10: b_param_word = b_param_10;
                4'd11: b_param_word = b_param_11;
                4'd12: b_param_word = b_param_12;
                4'd13: b_param_word = b_param_13;
                4'd14: b_param_word = b_param_14;
                default: b_param_word = b_param_15;
            endcase
        end
    endfunction
>>>>>>> ee8b039 (SW+HW)

    always_ff @(posedge clk) begin
        f_past_valid <= 1'b1;

        if (!rst_n) begin
            rst_n           <= 1'b1;
            start           <= 1'b0;
            launched        <= 1'b0;
            age             <= '0;
            observed_writes <= '0;
            mem_00          <= init_mem_00;
            mem_01          <= init_mem_01;
            mem_02          <= init_mem_02;
            mem_03          <= init_mem_03;
            mem_04          <= init_mem_04;
            mem_05          <= init_mem_05;
            mem_06          <= init_mem_06;
            mem_07          <= init_mem_07;
            mem_08          <= init_mem_08;
            mem_09          <= init_mem_09;
            mem_10          <= init_mem_10;
            mem_11          <= init_mem_11;
            mem_12          <= init_mem_12;
            mem_13          <= init_mem_13;
            mem_14          <= init_mem_14;
            mem_15          <= init_mem_15;
<<<<<<< HEAD
=======
            a_param         <= '0;
            b_param         <= '0;
>>>>>>> ee8b039 (SW+HW)
            h_rd_data       <= '0;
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

<<<<<<< HEAD
=======
            if (param_rd_en) begin
                a_param <= a_param_word(param_addr);
                b_param <= b_param_word(param_addr);
            end

>>>>>>> ee8b039 (SW+HW)
            if (h_rd_en) begin
                h_rd_data <= mem_word(h_addr);
            end

            if (h_wr_en) begin
<<<<<<< HEAD
                assert(h_addr == observed_writes[3:0]);
                assert(h_wr_data == expected_at_addr);
=======
>>>>>>> ee8b039 (SW+HW)
                case (h_addr)
                    4'd0:  mem_00 <= h_wr_data;
                    4'd1:  mem_01 <= h_wr_data;
                    4'd2:  mem_02 <= h_wr_data;
                    4'd3:  mem_03 <= h_wr_data;
                    4'd4:  mem_04 <= h_wr_data;
                    4'd5:  mem_05 <= h_wr_data;
                    4'd6:  mem_06 <= h_wr_data;
                    4'd7:  mem_07 <= h_wr_data;
                    4'd8:  mem_08 <= h_wr_data;
                    4'd9:  mem_09 <= h_wr_data;
                    4'd10: mem_10 <= h_wr_data;
                    4'd11: mem_11 <= h_wr_data;
                    4'd12: mem_12 <= h_wr_data;
                    4'd13: mem_13 <= h_wr_data;
                    4'd14: mem_14 <= h_wr_data;
                    default: mem_15 <= h_wr_data;
                endcase
                observed_writes <= observed_writes + 1'b1;
            end
        end
    end

    always_ff @(posedge clk) begin
<<<<<<< HEAD
        if (rst_n && launched) begin
            assert(observed_writes <= 5'd16);

            if (age != '0 && !done) begin
                assert(age <= 9'd145);
            end

            if (f_past_valid && $past(done)) begin
                assert(observed_writes == 5'd16);
                assert(mem_00 == expected_00);
                assert(mem_01 == expected_01);
                assert(mem_02 == expected_02);
                assert(mem_03 == expected_03);
                assert(mem_04 == expected_04);
                assert(mem_05 == expected_05);
                assert(mem_06 == expected_06);
                assert(mem_07 == expected_07);
                assert(mem_08 == expected_08);
                assert(mem_09 == expected_09);
                assert(mem_10 == expected_10);
                assert(mem_11 == expected_11);
                assert(mem_12 == expected_12);
                assert(mem_13 == expected_13);
                assert(mem_14 == expected_14);
                assert(mem_15 == expected_15);
            end

            if (f_past_valid && $past(done, 2)) begin
                assert(!done);
=======
        if (f_past_valid) begin
            if (age != '0) begin
                assert(age <= DONE_BOUND);
            end

            if (h_rd_en) begin
                assert(param_rd_en);
                assert(h_addr == param_addr);
            end

            if (h_wr_en) begin
                assert(h_addr == observed_writes[3:0]);
                assert(h_wr_data == sat_q412_33({dut.ah_wide_reg[31], dut.ah_wide_reg} +
                                                {dut.bx_wide_reg[31], dut.bx_wide_reg}));
            end

            if (done) begin
                assert(h_wr_en);
                assert(h_addr == 4'd15);
                assert(observed_writes == 5'd15);
>>>>>>> ee8b039 (SW+HW)
            end
        end
    end

    always_ff @(posedge clk) begin
<<<<<<< HEAD
        if (f_past_valid) begin
            cover($past(done));
        end
=======
        cover(done);
>>>>>>> ee8b039 (SW+HW)
    end

endmodule
