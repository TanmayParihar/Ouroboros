// ssm_datapath.sv
// Structural wiring of all Ouroboros SSM datapath components.
// No FSM logic lives here.

`timescale 1ns/1ps
import fixed_point_pkg::*;

module ssm_datapath (
    input  logic clk,
    input  logic rst_n,

    // External data interface
    input  logic signed [15:0] x_in,
    input  logic               x_wr_en,
    output logic               x_fifo_full,

    output logic signed [15:0] y_out,
    input  logic               y_rd_en,
    output logic               y_fifo_empty,

    // Parameter loading
    input  logic        param_wr_en,
    input  logic [3:0]  param_addr,
    input  logic [1:0]  param_sel,
    input  logic [15:0] param_data,

    // Control interface
    input  logic        ctrl_input_rd_en,
    output logic [15:0] ctrl_input_data,
    output logic        ctrl_input_empty,

    input  logic        ctrl_recur_start,
    input  logic [15:0] ctrl_recur_x_t,
    output logic        ctrl_recur_done,

    input  logic        ctrl_output_start,
    output logic [15:0] ctrl_output_y,
    output logic        ctrl_output_valid,
    output logic        ctrl_output_done,

    input  logic        ctrl_out_fifo_wr_en,
    input  logic [15:0] ctrl_out_fifo_data,

    input  logic        ctrl_h_clear,
    input  logic [3:0]  ctrl_h_clear_addr,

    // AXI read interface for h (debug)
    input  logic [3:0]  axi_h_addr,
    input  logic        axi_h_rd_en,
    output logic [15:0] axi_h_rd_data
);

    logic [15:0] a_bram_out, b_bram_out, c_bram_out;
    logic signed [15:0] recur_a_param, recur_b_param, out_c_param;

    logic [3:0] recur_param_addr;
    logic       recur_param_rd_en;

    logic [3:0] recur_h_addr;
    logic       recur_h_rd_en, recur_h_wr_en;
    logic [15:0] recur_h_rd_data, recur_h_wr_data;

    logic [3:0] out_h_addr;
    logic       out_h_rd_en;
    logic [15:0] out_h_data;

    logic [3:0] out_c_addr;
    logic       out_c_rd_en;

    logic [3:0]  portb_addr;
    logic        portb_en, portb_wr_en;
    logic [15:0] portb_data_in;
    logic [15:0] portb_data_out;

    sync_fifo #(.WIDTH(16), .DEPTH(256)) u_input_fifo (
        .clk      (clk),
        .rst_n    (rst_n),
        .wr_en    (x_wr_en),
        .rd_en    (ctrl_input_rd_en),
        .data_in  (x_in),
        .data_out (ctrl_input_data),
        .full     (x_fifo_full),
        .empty    (ctrl_input_empty),
        .count    ()
    );

    sync_fifo #(.WIDTH(16), .DEPTH(256)) u_output_fifo (
        .clk      (clk),
        .rst_n    (rst_n),
        .wr_en    (ctrl_out_fifo_wr_en),
        .rd_en    (y_rd_en),
        .data_in  (ctrl_out_fifo_data),
        .data_out (y_out),
        .full     (),
        .empty    (y_fifo_empty),
        .count    ()
    );

    bram_sdp #(.WIDTH(16), .DEPTH(16)) u_a_bram (
        .clk        (clk),
        .wr_en_a    (param_wr_en && (param_sel == 2'b00)),
        .addr_a     (param_addr),
        .data_in_a  (param_data),
        .en_b       (recur_param_rd_en),
        .addr_b     (recur_param_addr),
        .data_out_b (a_bram_out)
    );

    bram_sdp #(.WIDTH(16), .DEPTH(16)) u_b_bram (
        .clk        (clk),
        .wr_en_a    (param_wr_en && (param_sel == 2'b01)),
        .addr_a     (param_addr),
        .data_in_a  (param_data),
        .en_b       (recur_param_rd_en),
        .addr_b     (recur_param_addr),
        .data_out_b (b_bram_out)
    );

    bram_sdp #(.WIDTH(16), .DEPTH(16)) u_c_bram (
        .clk        (clk),
        .wr_en_a    (param_wr_en && (param_sel == 2'b10)),
        .addr_a     (param_addr),
        .data_in_a  (param_data),
        .en_b       (out_c_rd_en),
        .addr_b     (out_c_addr),
        .data_out_b (c_bram_out)
    );

    assign recur_a_param = $signed(a_bram_out) >>> 2;
    assign recur_b_param = $signed(b_bram_out) >>> 2;
    assign out_c_param   = $signed(c_bram_out) >>> 2;

    assign portb_addr    = ctrl_h_clear ? ctrl_h_clear_addr : 
                           out_h_rd_en  ? out_h_addr :
                           axi_h_addr;
    assign portb_en      = ctrl_h_clear | out_h_rd_en | axi_h_rd_en;
    assign portb_wr_en   = ctrl_h_clear;
    assign portb_data_in = 16'h0000;
    assign out_h_data    = portb_data_out;
    assign axi_h_rd_data = portb_data_out;

    bram_tdp #(.WIDTH(16), .DEPTH(16)) u_hstate (
        .clk        (clk),
        .en_a       (recur_h_rd_en | recur_h_wr_en),
        .wr_en_a    (recur_h_wr_en),
        .addr_a     (recur_h_addr),
        .data_in_a  (recur_h_wr_data),
        .data_out_a (recur_h_rd_data),
        .en_b       (portb_en),
        .wr_en_b    (portb_wr_en),
        .addr_b     (portb_addr),
        .data_in_b  (portb_data_in),
        .data_out_b (portb_data_out)
    );

    recurrence_unit u_recur (
        .clk       (clk),
        .rst_n     (rst_n),
        .start     (ctrl_recur_start),
        .x_t       (ctrl_recur_x_t),
        .param_addr(recur_param_addr),
        .param_rd_en(recur_param_rd_en),
        .a_param   (recur_a_param),
        .b_param   (recur_b_param),
        .h_addr    (recur_h_addr),
        .h_rd_en   (recur_h_rd_en),
        .h_rd_data (recur_h_rd_data),
        .h_wr_data (recur_h_wr_data),
        .h_wr_en   (recur_h_wr_en),
        .done      (ctrl_recur_done)
    );

    output_unit u_out (
        .clk      (clk),
        .rst_n    (rst_n),
        .start    (ctrl_output_start),
        .h_addr   (out_h_addr),
        .h_rd_en  (out_h_rd_en),
        .h_data   (out_h_data),
        .c_addr   (out_c_addr),
        .c_rd_en  (out_c_rd_en),
        .c_data   (out_c_param),
        .y_out    (ctrl_output_y),
        .y_valid  (ctrl_output_valid),
        .done     (ctrl_output_done)
    );

endmodule
