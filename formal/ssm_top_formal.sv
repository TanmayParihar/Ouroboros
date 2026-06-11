`timescale 1ns/1ps
import fixed_point_pkg::*;

module ssm_top_formal;

    localparam int TOKEN_COUNT = 1;
<<<<<<< HEAD
    localparam int DONE_BOUND = 300;
=======
    localparam int DONE_BOUND = 400;
>>>>>>> ee8b039 (SW+HW)

    localparam int PHASE_LOAD_A = 0;
    localparam int PHASE_LOAD_B = 1;
    localparam int PHASE_LOAD_C = 2;
    localparam int PHASE_LOAD_X = 3;
    localparam int PHASE_START  = 4;
    localparam int PHASE_WAIT   = 5;
    localparam int PHASE_READ   = 6;
    localparam int PHASE_DONE   = 7;

    (* gclk *) logic clk;

    logic rst_n = 1'b0;
    logic start = 1'b0;
    logic signed [15:0] x_in = '0;
    logic x_wr_en = 1'b0;
    logic x_fifo_full;
    logic signed [15:0] y_out;
    logic y_rd_en = 1'b0;
    logic y_fifo_empty;
    logic param_wr_en = 1'b0;
    logic [3:0] param_addr = '0;
    logic [1:0] param_sel = '0;
    logic signed [15:0] param_data = '0;
    logic busy;
    logic done;
    logic error;

    logic [3:0] phase = PHASE_LOAD_A;
    logic [4:0] load_index = '0;
    logic [9:0] wait_age = '0;
    logic [2:0] read_index = '0;
    logic read_pending = 1'b0;
    logic f_past_valid = 1'b0;

    (* anyconst *) logic signed [15:0] a_param_q214;
    (* anyconst *) logic signed [15:0] b_param_q214;
    (* anyconst *) logic signed [15:0] c_param_00;
    (* anyconst *) logic signed [15:0] c_param_01;
    (* anyconst *) logic signed [15:0] c_param_02;
    (* anyconst *) logic signed [15:0] c_param_03;
    (* anyconst *) logic signed [15:0] c_param_04;
    (* anyconst *) logic signed [15:0] c_param_05;
    (* anyconst *) logic signed [15:0] c_param_06;
    (* anyconst *) logic signed [15:0] c_param_07;
    (* anyconst *) logic signed [15:0] c_param_08;
    (* anyconst *) logic signed [15:0] c_param_09;
    (* anyconst *) logic signed [15:0] c_param_10;
    (* anyconst *) logic signed [15:0] c_param_11;
    (* anyconst *) logic signed [15:0] c_param_12;
    (* anyconst *) logic signed [15:0] c_param_13;
    (* anyconst *) logic signed [15:0] c_param_14;
    (* anyconst *) logic signed [15:0] c_param_15;
    (* anyconst *) logic signed [15:0] token_0_q412;

    logic signed [15:0] a_q412;
    logic signed [15:0] b_q412;
    logic signed [15:0] c_q412_00;
    logic signed [15:0] c_q412_01;
    logic signed [15:0] c_q412_02;
    logic signed [15:0] c_q412_03;
    logic signed [15:0] c_q412_04;
    logic signed [15:0] c_q412_05;
    logic signed [15:0] c_q412_06;
    logic signed [15:0] c_q412_07;
    logic signed [15:0] c_q412_08;
    logic signed [15:0] c_q412_09;
    logic signed [15:0] c_q412_10;
    logic signed [15:0] c_q412_11;
    logic signed [15:0] c_q412_12;
    logic signed [15:0] c_q412_13;
    logic signed [15:0] c_q412_14;
    logic signed [15:0] c_q412_15;
    logic signed [15:0] a_bar_0;
    logic signed [15:0] b_bar_0;
    logic signed [15:0] h_after_0;
    logic signed [39:0] expected_accum;
    logic signed [15:0] expected_y_0;
    logic [7:0] expected_sp_addr;
    logic [7:0] expected_exp_addr;
    logic signed [15:0] expected_delta;
    logic signed [15:0] expected_a_delta;
    logic signed [15:0] ref_sp_out;
    logic signed [15:0] ref_exp_out;

    ssm_top dut (
        .clk         (clk),
        .rst_n       (rst_n),
        .start       (start),
        .busy        (busy),
        .done        (done),
        .error       (error),
        .x_in        (x_in),
        .x_wr_en     (x_wr_en),
        .x_fifo_full (x_fifo_full),
        .y_out       (y_out),
        .y_rd_en     (y_rd_en),
        .y_fifo_empty(y_fifo_empty),
        .param_wr_en (param_wr_en),
        .param_addr  (param_addr),
        .param_sel   (param_sel),
        .param_data  (param_data)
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

    function automatic logic signed [15:0] c_param_word(input logic [3:0] addr);
        begin
            case (addr)
                4'd0:  c_param_word = c_param_00;
                4'd1:  c_param_word = c_param_01;
                4'd2:  c_param_word = c_param_02;
                4'd3:  c_param_word = c_param_03;
                4'd4:  c_param_word = c_param_04;
                4'd5:  c_param_word = c_param_05;
                4'd6:  c_param_word = c_param_06;
                4'd7:  c_param_word = c_param_07;
                4'd8:  c_param_word = c_param_08;
                4'd9:  c_param_word = c_param_09;
                4'd10: c_param_word = c_param_10;
                4'd11: c_param_word = c_param_11;
                4'd12: c_param_word = c_param_12;
                4'd13: c_param_word = c_param_13;
                4'd14: c_param_word = c_param_14;
                default: c_param_word = c_param_15;
            endcase
        end
    endfunction

    function automatic logic signed [15:0] q214_to_q412_ref_local(input logic signed [15:0] value);
        q214_to_q412_ref_local = value >>> 2;
    endfunction

    function automatic logic [7:0] softplus_addr_ref_local(input logic signed [15:0] delta_raw);
        softplus_addr_ref_local = ((16'($unsigned(delta_raw)) + 16'd32768) & 16'hFFFF) >> 8;
    endfunction

    function automatic logic [7:0] exp_addr_ref_local(input logic signed [15:0] a_delta_q412);
        exp_addr_ref_local = (((16'($unsigned(a_delta_q412)) + 16'd32768) & 16'hFFFF) >> 7) & 8'hFF;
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

    function automatic logic signed [15:0] recurrence_ref_local(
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
            recurrence_ref_local = sat_q412_33(sum_wide);
        end
    endfunction

    always_comb begin
        a_q412 = q214_to_q412_ref_local(a_param_q214);
        b_q412 = q214_to_q412_ref_local(b_param_q214);

        c_q412_00 = q214_to_q412_ref_local(c_param_00);
        c_q412_01 = q214_to_q412_ref_local(c_param_01);
        c_q412_02 = q214_to_q412_ref_local(c_param_02);
        c_q412_03 = q214_to_q412_ref_local(c_param_03);
        c_q412_04 = q214_to_q412_ref_local(c_param_04);
        c_q412_05 = q214_to_q412_ref_local(c_param_05);
        c_q412_06 = q214_to_q412_ref_local(c_param_06);
        c_q412_07 = q214_to_q412_ref_local(c_param_07);
        c_q412_08 = q214_to_q412_ref_local(c_param_08);
        c_q412_09 = q214_to_q412_ref_local(c_param_09);
        c_q412_10 = q214_to_q412_ref_local(c_param_10);
        c_q412_11 = q214_to_q412_ref_local(c_param_11);
        c_q412_12 = q214_to_q412_ref_local(c_param_12);
        c_q412_13 = q214_to_q412_ref_local(c_param_13);
        c_q412_14 = q214_to_q412_ref_local(c_param_14);
        c_q412_15 = q214_to_q412_ref_local(c_param_15);

        expected_sp_addr  = softplus_addr_ref_local(token_0_q412);
        expected_delta    = ref_sp_out;
        expected_a_delta  = sat_q412_32($signed(a_q412) * $signed(ref_sp_out));
        expected_exp_addr = exp_addr_ref_local(expected_a_delta);
        a_bar_0 = ref_exp_out;
        b_bar_0 = sat_q412_32($signed(ref_sp_out) * $signed(b_q412));
        h_after_0 = recurrence_ref_local(16'sh0000, token_0_q412, a_bar_0, b_bar_0);

        expected_accum =
            $signed(c_q412_00) * $signed(h_after_0) +
            $signed(c_q412_01) * $signed(h_after_0) +
            $signed(c_q412_02) * $signed(h_after_0) +
            $signed(c_q412_03) * $signed(h_after_0) +
            $signed(c_q412_04) * $signed(h_after_0) +
            $signed(c_q412_05) * $signed(h_after_0) +
            $signed(c_q412_06) * $signed(h_after_0) +
            $signed(c_q412_07) * $signed(h_after_0) +
            $signed(c_q412_08) * $signed(h_after_0) +
            $signed(c_q412_09) * $signed(h_after_0) +
            $signed(c_q412_10) * $signed(h_after_0) +
            $signed(c_q412_11) * $signed(h_after_0) +
            $signed(c_q412_12) * $signed(h_after_0) +
            $signed(c_q412_13) * $signed(h_after_0) +
            $signed(c_q412_14) * $signed(h_after_0) +
            $signed(c_q412_15) * $signed(h_after_0);
        expected_y_0 = sat_q412_40(expected_accum);
    end

    always_ff @(posedge clk) begin
        f_past_valid <= 1'b1;

        if (!rst_n) begin
            rst_n        <= 1'b1;
            start        <= 1'b0;
            x_wr_en      <= 1'b0;
            y_rd_en      <= 1'b0;
            param_wr_en  <= 1'b0;
            phase        <= PHASE_LOAD_A;
            load_index   <= '0;
            wait_age     <= '0;
            read_index   <= '0;
            read_pending <= 1'b0;
        end else begin
            start       <= 1'b0;
            x_wr_en     <= 1'b0;
            y_rd_en     <= 1'b0;
            param_wr_en <= 1'b0;

            case (phase)
                PHASE_LOAD_A: begin
                    param_wr_en <= 1'b1;
                    param_sel   <= 2'b00;
                    param_addr  <= 4'd0;
                    param_data  <= a_param_q214;
                    phase       <= PHASE_LOAD_B;
                end

                PHASE_LOAD_B: begin
                    param_wr_en <= 1'b1;
                    param_sel   <= 2'b01;
                    param_addr  <= 4'd0;
                    param_data  <= b_param_q214;
                    phase       <= PHASE_LOAD_C;
                    load_index  <= '0;
                end

                PHASE_LOAD_C: begin
                    param_wr_en <= 1'b1;
                    param_sel   <= 2'b10;
                    param_addr  <= load_index[3:0];
                    param_data  <= c_param_word(load_index[3:0]);
                    if (load_index == 5'd15) begin
                        phase      <= PHASE_LOAD_X;
                        load_index <= '0;
                    end else begin
                        load_index <= load_index + 1'b1;
                    end
                end

                PHASE_LOAD_X: begin
                    x_wr_en <= 1'b1;
                    x_in    <= token_0_q412;
                    phase   <= PHASE_START;
                end

                PHASE_START: begin
                    start    <= 1'b1;
                    phase    <= PHASE_WAIT;
                    wait_age <= '0;
                end

                PHASE_WAIT: begin
                    wait_age <= wait_age + 1'b1;
                    if (done) begin
                        phase <= PHASE_READ;
                    end
                end

                PHASE_READ: begin
                    if (read_index < TOKEN_COUNT) begin
                        if (!read_pending) begin
                            y_rd_en <= 1'b1;
                            read_pending <= 1'b1;
                        end else begin
                            read_pending <= 1'b0;
                            read_index <= read_index + 1'b1;
                            if (read_index == TOKEN_COUNT - 1) begin
                                phase <= PHASE_DONE;
                            end
                        end
                    end
                end

                default: begin
                    phase <= PHASE_DONE;
                end
            endcase
        end
    end

    always_ff @(posedge clk) begin
        if (f_past_valid) begin
            assert(!error);
            assert(!x_fifo_full);

            if (phase == PHASE_WAIT) begin
                assert(wait_age <= DONE_BOUND);
            end

            if (f_past_valid && $past(phase == PHASE_READ && read_pending)) begin
                assert($past(read_index) == 0);
                assert(y_out == expected_y_0);
            end

            if (phase == PHASE_DONE) begin
                assert(y_fifo_empty);
            end
        end
    end

    always_ff @(posedge clk) begin
        cover(phase == PHASE_DONE);
    end

endmodule
