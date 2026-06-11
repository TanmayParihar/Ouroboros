`timescale 1ns/1ps
import fixed_point_pkg::*;

module ssm_control_formal;

<<<<<<< HEAD
    localparam int DISC_LAT  = 10;
    localparam int RECUR_LAT = 130;
=======
    localparam int RECUR_LAT = 260;
>>>>>>> ee8b039 (SW+HW)
    localparam int OUT_LAT   = 68;

    (* gclk *) logic clk;

    logic rst_n = 1'b0;
    logic start = 1'b0;
    logic launched = 1'b0;
    logic f_past_valid = 1'b0;

    logic busy;
    logic done;
    logic error;

    logic ctrl_input_rd_en;
    (* anyconst *) logic [15:0] ctrl_input_data;
    logic ctrl_input_empty;

<<<<<<< HEAD
    logic [3:0] ctrl_param_addr;
    logic ctrl_param_rd_en;
    (* anyconst *) logic [15:0] ctrl_a_param;
    (* anyconst *) logic [15:0] ctrl_b_param;
    (* anyconst *) logic [15:0] ctrl_c_param;

    logic ctrl_disc_start;
    logic [15:0] ctrl_disc_delta_raw;
    logic [15:0] ctrl_disc_a_in;
    logic [15:0] ctrl_disc_b_in;
    (* anyconst *) logic [15:0] ctrl_disc_a_bar;
    (* anyconst *) logic [15:0] ctrl_disc_b_bar;
    logic ctrl_disc_done;

    logic ctrl_recur_start;
    logic [15:0] ctrl_recur_x_t;
    logic [15:0] ctrl_recur_a_bar;
    logic [15:0] ctrl_recur_b_bar;
    logic ctrl_recur_done;

    logic ctrl_output_active;
    logic ctrl_output_start;
    (* anyconst *) logic [15:0] ctrl_output_y;
    (* anyconst *) logic ctrl_output_valid;
=======
    logic ctrl_recur_start;
    logic [15:0] ctrl_recur_x_t;
    logic ctrl_recur_done;

    logic ctrl_output_start;
    (* anyconst *) logic [15:0] ctrl_output_y;
    logic ctrl_output_valid;
>>>>>>> ee8b039 (SW+HW)
    logic ctrl_output_done;

    logic ctrl_out_fifo_wr_en;
    logic [15:0] ctrl_out_fifo_data;

    logic ctrl_h_clear;
    logic [3:0] ctrl_h_clear_addr;

    (* anyconst *) logic [7:0] initial_tokens;

<<<<<<< HEAD
    logic [DISC_LAT:1] disc_pipe = '0;
=======
>>>>>>> ee8b039 (SW+HW)
    logic [RECUR_LAT:1] recur_pipe = '0;
    logic [OUT_LAT:1] out_pipe = '0;

    logic [8:0] fifo_reads = '0;
<<<<<<< HEAD
    logic [8:0] disc_starts = '0;
    logic [8:0] recur_starts = '0;
    logic [8:0] output_starts = '0;
    logic [8:0] output_writes = '0;
=======
    logic [8:0] recur_starts = '0;
    logic [8:0] output_starts = '0;
    logic [8:0] output_writes = '0;
    logic [4:0] clear_writes = '0;
>>>>>>> ee8b039 (SW+HW)

    ssm_control dut (
        .clk                (clk),
        .rst_n              (rst_n),
        .start              (start),
        .busy               (busy),
        .done               (done),
        .error              (error),
        .ctrl_input_rd_en   (ctrl_input_rd_en),
        .ctrl_input_data    (ctrl_input_data),
        .ctrl_input_empty   (ctrl_input_empty),
<<<<<<< HEAD
        .ctrl_param_addr    (ctrl_param_addr),
        .ctrl_param_rd_en   (ctrl_param_rd_en),
        .ctrl_a_param       (ctrl_a_param),
        .ctrl_b_param       (ctrl_b_param),
        .ctrl_c_param       (ctrl_c_param),
        .ctrl_disc_start    (ctrl_disc_start),
        .ctrl_disc_delta_raw(ctrl_disc_delta_raw),
        .ctrl_disc_a_in     (ctrl_disc_a_in),
        .ctrl_disc_b_in     (ctrl_disc_b_in),
        .ctrl_disc_a_bar    (ctrl_disc_a_bar),
        .ctrl_disc_b_bar    (ctrl_disc_b_bar),
        .ctrl_disc_done     (ctrl_disc_done),
        .ctrl_recur_start   (ctrl_recur_start),
        .ctrl_recur_x_t     (ctrl_recur_x_t),
        .ctrl_recur_a_bar   (ctrl_recur_a_bar),
        .ctrl_recur_b_bar   (ctrl_recur_b_bar),
        .ctrl_recur_done    (ctrl_recur_done),
        .ctrl_output_active (ctrl_output_active),
=======
        .ctrl_recur_start   (ctrl_recur_start),
        .ctrl_recur_x_t     (ctrl_recur_x_t),
        .ctrl_recur_done    (ctrl_recur_done),
>>>>>>> ee8b039 (SW+HW)
        .ctrl_output_start  (ctrl_output_start),
        .ctrl_output_y      (ctrl_output_y),
        .ctrl_output_valid  (ctrl_output_valid),
        .ctrl_output_done   (ctrl_output_done),
        .ctrl_out_fifo_wr_en(ctrl_out_fifo_wr_en),
        .ctrl_out_fifo_data (ctrl_out_fifo_data),
        .ctrl_h_clear       (ctrl_h_clear),
        .ctrl_h_clear_addr  (ctrl_h_clear_addr)
    );

    always_comb begin
<<<<<<< HEAD
        ctrl_input_empty = (fifo_reads >= initial_tokens);
        ctrl_disc_done   = disc_pipe[DISC_LAT];
        ctrl_recur_done  = recur_pipe[RECUR_LAT];
        ctrl_output_done = out_pipe[OUT_LAT];
=======
        ctrl_input_empty  = (fifo_reads >= initial_tokens);
        ctrl_recur_done   = recur_pipe[RECUR_LAT];
        ctrl_output_valid = out_pipe[OUT_LAT];
        ctrl_output_done  = out_pipe[OUT_LAT];
>>>>>>> ee8b039 (SW+HW)
    end

    always_ff @(posedge clk) begin
        f_past_valid <= 1'b1;

        if (!rst_n) begin
            rst_n          <= 1'b1;
            start          <= 1'b0;
            launched       <= 1'b0;
<<<<<<< HEAD
            disc_pipe      <= '0;
            recur_pipe     <= '0;
            out_pipe       <= '0;
            fifo_reads     <= '0;
            disc_starts    <= '0;
            recur_starts   <= '0;
            output_starts  <= '0;
            output_writes  <= '0;
=======
            recur_pipe     <= '0;
            out_pipe       <= '0;
            fifo_reads     <= '0;
            recur_starts   <= '0;
            output_starts  <= '0;
            output_writes  <= '0;
            clear_writes   <= '0;
>>>>>>> ee8b039 (SW+HW)
        end else begin
            if (!launched) begin
                start    <= 1'b1;
                launched <= 1'b1;
            end else begin
                start <= 1'b0;
            end

<<<<<<< HEAD
            disc_pipe  <= {disc_pipe[DISC_LAT-1:1], ctrl_disc_start};
=======
>>>>>>> ee8b039 (SW+HW)
            recur_pipe <= {recur_pipe[RECUR_LAT-1:1], ctrl_recur_start};
            out_pipe   <= {out_pipe[OUT_LAT-1:1], ctrl_output_start};

            if (ctrl_input_rd_en && !ctrl_input_empty) begin
                fifo_reads <= fifo_reads + 1'b1;
            end
<<<<<<< HEAD
            if (ctrl_disc_start) begin
                disc_starts <= disc_starts + 1'b1;
            end
=======
>>>>>>> ee8b039 (SW+HW)
            if (ctrl_recur_start) begin
                recur_starts <= recur_starts + 1'b1;
            end
            if (ctrl_output_start) begin
                output_starts <= output_starts + 1'b1;
            end
            if (ctrl_out_fifo_wr_en) begin
                output_writes <= output_writes + 1'b1;
            end
<<<<<<< HEAD
=======
            if (ctrl_h_clear) begin
                clear_writes <= clear_writes + 1'b1;
            end
>>>>>>> ee8b039 (SW+HW)
        end
    end

    always_ff @(posedge clk) begin
        if (f_past_valid) begin
            assume(initial_tokens <= SEQ_LEN[7:0]);

            assert(!(done && error));
            assert(!error);

<<<<<<< HEAD
            assert(fifo_reads <= initial_tokens);
            assert(disc_starts <= fifo_reads);
            assert(recur_starts <= disc_starts);
=======
            assert(clear_writes <= 16);
            assert(fifo_reads <= initial_tokens);
            assert(recur_starts <= fifo_reads);
>>>>>>> ee8b039 (SW+HW)
            assert(output_starts <= recur_starts);
            assert(output_writes <= output_starts);
            assert(output_writes <= fifo_reads);

<<<<<<< HEAD
=======
            if (ctrl_h_clear) begin
                assert(clear_writes < 16);
                assert(busy);
            end

>>>>>>> ee8b039 (SW+HW)
            if (ctrl_input_rd_en) begin
                assert(!ctrl_input_empty);
                assert(busy);
            end

            if (ctrl_recur_start) begin
<<<<<<< HEAD
                assert(disc_starts > recur_starts);
=======
                assert(fifo_reads > recur_starts);
>>>>>>> ee8b039 (SW+HW)
            end

            if (ctrl_output_start) begin
                assert(recur_starts > output_starts);
            end

            if (ctrl_out_fifo_wr_en) begin
                assert(output_starts > output_writes);
<<<<<<< HEAD
=======
                assert(ctrl_out_fifo_data == ctrl_output_y);
>>>>>>> ee8b039 (SW+HW)
            end

            if (done) begin
                assert(!busy);
<<<<<<< HEAD
=======
                assert(clear_writes == 16);
>>>>>>> ee8b039 (SW+HW)
                assert(output_writes == fifo_reads);
                assert(fifo_reads == initial_tokens || fifo_reads == SEQ_LEN[7:0]);
            end
        end
    end

    always_ff @(posedge clk) begin
        cover(done);
    end

endmodule
