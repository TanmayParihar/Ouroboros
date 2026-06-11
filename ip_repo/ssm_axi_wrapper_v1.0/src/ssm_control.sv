// ssm_control.sv
// Master FSM for the Ouroboros SSM core.
//
// Token pipeline per state:
//   S0_IDLE       wait for start
//   S1_CLEAR      clear h[0..15]
//   S2_INPUT      request next token from input FIFO
//   S2b_FIFO_WAIT wait 1 cycle for FIFO registered output
//   S3_RECUR      launch recurrence_unit for the token
//   S4_RECUR_WAIT wait for recurrence_unit done
//   S5_OUTPUT     launch output_unit, wait for output_done
//   S6_WRITE      write y to output FIFO
//   S7_CHECK      advance token counter and continue or finish
//   S8_DONE       assert done, return to IDLE
//   S9_ERROR      assert error, return to IDLE

`timescale 1ns/1ps
import fixed_point_pkg::*;

module ssm_control (
    input  logic clk,
    input  logic rst_n,

    // Top-level
    input  logic seq_start,
    input  logic token_valid,
    output logic busy,
    output logic done,
    output logic error,

    // Input FIFO
    output logic        ctrl_input_rd_en,
    input  logic [15:0] ctrl_input_data,
    input  logic        ctrl_input_empty,

    // Recurrence
    output logic        ctrl_recur_start,
    output logic [15:0] ctrl_recur_x_t,
    input  logic        ctrl_recur_done,

    // Output unit
    output logic        ctrl_output_start,
    input  logic [15:0] ctrl_output_y,
    input  logic        ctrl_output_valid,
    input  logic        ctrl_output_done,

    // Output FIFO write
    output logic        ctrl_out_fifo_wr_en,
    output logic [15:0] ctrl_out_fifo_data,

    // Hidden state clear
    output logic        ctrl_h_clear,
    output logic [3:0]  ctrl_h_clear_addr
);

    typedef enum logic [3:0] {
        S0_IDLE,
        S1_CLEAR,
        S1_WAIT,      // Wait for token after clear
        S2_INPUT,
        S2b_FIFO_WAIT,
        S3_RECUR,
        S4_RECUR_WAIT,
        S5_OUTPUT,
        S6_WRITE,
        S7_CHECK,
        S8_DONE,
        S9_ERROR
    } state_t;

    state_t state;

    logic [7:0] token_counter;
    logic [3:0] clear_counter;
    logic [8:0] timeout_cnt;
    logic       processing_seq;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            state               <= S0_IDLE;
            busy                <= 1'b0;
            done                <= 1'b0;
            error               <= 1'b0;
            token_counter       <= '0;
            clear_counter       <= '0;
            timeout_cnt         <= '0;
            processing_seq      <= 1'b0;
            ctrl_input_rd_en    <= 1'b0;
            ctrl_recur_start    <= 1'b0;
            ctrl_recur_x_t      <= '0;
            ctrl_output_start   <= 1'b0;
            ctrl_out_fifo_wr_en <= 1'b0;
            ctrl_out_fifo_data  <= '0;
            ctrl_h_clear        <= 1'b0;
            ctrl_h_clear_addr   <= '0;
        end else begin
            error               <= 1'b0;
            ctrl_input_rd_en    <= 1'b0;
            ctrl_recur_start    <= 1'b0;
            ctrl_output_start   <= 1'b0;
            ctrl_out_fifo_wr_en <= 1'b0;
            ctrl_h_clear        <= 1'b0;

            case (state)
                S0_IDLE: begin
                    busy <= 1'b0;
                    if (seq_start) begin
                        done          <= 1'b0;
                        busy          <= 1'b1;
                        token_counter <= '0;
                        clear_counter <= '0;
                        timeout_cnt   <= '0;
                        processing_seq <= 1'b1;
                        state         <= S1_CLEAR;
                    end else if (token_valid) begin
                        done          <= 1'b0;
                        busy          <= 1'b1;
                        state         <= S2_INPUT;
                    end
                end

                S1_CLEAR: begin
                    ctrl_h_clear      <= 1'b1;
                    ctrl_h_clear_addr <= clear_counter;
                    if (clear_counter == 4'd15) begin
                        state <= S1_WAIT;
                    end else begin
                        clear_counter <= clear_counter + 1'b1;
                    end
                end

                S1_WAIT: begin
                    busy <= 1'b0;
                    if (seq_start) begin
                        done          <= 1'b0;
                        busy          <= 1'b1;
                        token_counter <= '0;
                        clear_counter <= '0;
                        processing_seq <= 1'b1;
                        state         <= S1_CLEAR;
                    end else if (token_valid || (processing_seq && !ctrl_input_empty)) begin
                        done  <= 1'b0;
                        busy  <= 1'b1;
                        state <= S2_INPUT;
                    end else if (processing_seq && ctrl_input_empty) begin
                        processing_seq <= 1'b0;
                    end
                end

                S2_INPUT: begin
                    if (!ctrl_input_empty) begin
                        ctrl_input_rd_en <= 1'b1;
                        state            <= S2b_FIFO_WAIT;
                    end
                end

                S2b_FIFO_WAIT: begin
                    state <= S3_RECUR;
                end

                S3_RECUR: begin
                    ctrl_recur_x_t   <= ctrl_input_data;
                    ctrl_recur_start <= 1'b1;
                    timeout_cnt      <= '0;
                    state            <= S4_RECUR_WAIT;
                end

                S4_RECUR_WAIT: begin
                    timeout_cnt <= timeout_cnt + 1'b1;
                    if (timeout_cnt == 9'd511) begin
                        state <= S9_ERROR;
                    end else if (ctrl_recur_done) begin
                        ctrl_output_start <= 1'b1;
                        timeout_cnt       <= '0;
                        state             <= S5_OUTPUT;
                    end
                end

                S5_OUTPUT: begin
                    timeout_cnt <= timeout_cnt + 1'b1;
                    if (timeout_cnt == 9'd200) begin
                        state <= S9_ERROR;
                    end else if (ctrl_output_done || ctrl_output_valid) begin
                        ctrl_out_fifo_wr_en <= 1'b1;
                        ctrl_out_fifo_data  <= ctrl_output_y;
                        state               <= S6_WRITE;
                    end
                end

                S6_WRITE: begin
                    state <= S7_CHECK;
                end

                S7_CHECK: begin
                    token_counter <= token_counter + 1'b1;
                    done          <= 1'b1;
                    state         <= S1_WAIT;
                end

                S8_DONE: begin
                    done  <= 1'b1;
                    busy  <= 1'b0;
                    processing_seq <= 1'b0;
                    state <= S0_IDLE;
                end

                S9_ERROR: begin
                    error <= 1'b1;
                    busy  <= 1'b0;
                    processing_seq <= 1'b0;
                    state <= S0_IDLE;
                end

                default: state <= S9_ERROR;
            endcase
        end
    end

endmodule