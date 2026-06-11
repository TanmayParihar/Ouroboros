// ssm_top.sv
// Top-level Ouroboros SSM IP core.
// Connects ssm_datapath and ssm_control.

`timescale 1ns/1ps
import fixed_point_pkg::*;

module ssm_top (
    input  logic clk,
    input  logic rst_n,

    // Control
    input  logic seq_start,
    input  logic token_valid,
    output logic busy,
    output logic done,
    output logic error,

    // Data input
    input  logic signed [15:0] x_in,
    input  logic               x_wr_en,
    output logic               x_fifo_full,

    // Data output
    output logic signed [15:0] y_out,
    input  logic               y_rd_en,
    output logic               y_fifo_empty,

    // Parameter loading
    input  logic        param_wr_en,
    input  logic [3:0]  param_addr,
    input  logic [1:0]  param_sel,
    input  logic [15:0] param_data,

    // AXI read interface for h (debug)
    input  logic [3:0]  axi_h_addr,
    input  logic        axi_h_rd_en,
    output logic [15:0] axi_h_rd_data
);

    logic        ctrl_input_rd_en, ctrl_input_empty;
    logic [15:0] ctrl_input_data;

    logic        ctrl_recur_start, ctrl_recur_done;
    logic [15:0] ctrl_recur_x_t;

    logic        ctrl_output_start, ctrl_output_valid, ctrl_output_done;
    logic [15:0] ctrl_output_y;

    logic        ctrl_out_fifo_wr_en;
    logic [15:0] ctrl_out_fifo_data;

    logic        ctrl_h_clear;
    logic [3:0]  ctrl_h_clear_addr;

    ssm_datapath u_datapath (
        .clk                 (clk),
        .rst_n               (rst_n),
        .x_in                (x_in),
        .x_wr_en             (x_wr_en),
        .x_fifo_full         (x_fifo_full),
        .y_out               (y_out),
        .y_rd_en             (y_rd_en),
        .y_fifo_empty        (y_fifo_empty),
        .param_wr_en         (param_wr_en),
        .param_addr          (param_addr),
        .param_sel           (param_sel),
        .param_data          (param_data),
        .ctrl_input_rd_en    (ctrl_input_rd_en),
        .ctrl_input_data     (ctrl_input_data),
        .ctrl_input_empty    (ctrl_input_empty),
        .ctrl_recur_start    (ctrl_recur_start),
        .ctrl_recur_x_t      (ctrl_recur_x_t),
        .ctrl_recur_done     (ctrl_recur_done),
        .ctrl_output_start   (ctrl_output_start),
        .ctrl_output_y       (ctrl_output_y),
        .ctrl_output_valid   (ctrl_output_valid),
        .ctrl_output_done    (ctrl_output_done),
        .ctrl_out_fifo_wr_en (ctrl_out_fifo_wr_en),
        .ctrl_out_fifo_data  (ctrl_out_fifo_data),
        .ctrl_h_clear        (ctrl_h_clear),
        .ctrl_h_clear_addr   (ctrl_h_clear_addr),
        .axi_h_addr          (axi_h_addr),
        .axi_h_rd_en         (axi_h_rd_en),
        .axi_h_rd_data       (axi_h_rd_data)
    );

    ssm_control u_control (
        .clk                 (clk),
        .rst_n               (rst_n),
        .seq_start           (seq_start),
        .token_valid         (token_valid),
        .busy                (busy),
        .done                (done),
        .error               (error),
        .ctrl_input_rd_en    (ctrl_input_rd_en),
        .ctrl_input_data     (ctrl_input_data),
        .ctrl_input_empty    (ctrl_input_empty),
        .ctrl_recur_start    (ctrl_recur_start),
        .ctrl_recur_x_t      (ctrl_recur_x_t),
        .ctrl_recur_done     (ctrl_recur_done),
        .ctrl_output_start   (ctrl_output_start),
        .ctrl_output_y       (ctrl_output_y),
        .ctrl_output_valid   (ctrl_output_valid),
        .ctrl_output_done    (ctrl_output_done),
        .ctrl_out_fifo_wr_en (ctrl_out_fifo_wr_en),
        .ctrl_out_fifo_data  (ctrl_out_fifo_data),
        .ctrl_h_clear        (ctrl_h_clear),
        .ctrl_h_clear_addr   (ctrl_h_clear_addr)
    );

endmodule
