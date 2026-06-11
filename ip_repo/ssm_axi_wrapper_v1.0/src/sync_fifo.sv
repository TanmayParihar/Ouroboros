// sync_fifo.sv
// Parameterized synchronous FIFO — input/output buffering for Ouroboros SSM.
// Uses a register-based circular buffer with one extra pointer MSB for full/empty.

`timescale 1ns/1ps

module sync_fifo #(
    parameter int WIDTH = 16,
    parameter int DEPTH = 256
) (
    input  logic                        clk,
    input  logic                        rst_n,
    input  logic                        wr_en,
    input  logic                        rd_en,
    input  logic [WIDTH-1:0]            data_in,
    output logic [WIDTH-1:0]            data_out,
    output logic                        full,
    output logic                        empty,
    output logic [$clog2(DEPTH):0]      count
);

    localparam PTR_W = $clog2(DEPTH) + 1;  // extra MSB for full/empty

    logic [WIDTH-1:0]   mem  [0:DEPTH-1];
    logic [PTR_W-1:0]   wr_ptr, rd_ptr;

    // Full/empty detection
    assign empty = (wr_ptr == rd_ptr);
    assign full  = (wr_ptr[PTR_W-1] != rd_ptr[PTR_W-1]) &&
                   (wr_ptr[PTR_W-2:0] == rd_ptr[PTR_W-2:0]);
    assign count = wr_ptr - rd_ptr;

    // Write
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            wr_ptr <= '0;
        end else if (wr_en && !full) begin
            mem[wr_ptr[$clog2(DEPTH)-1:0]] <= data_in;
            wr_ptr <= wr_ptr + 1'b1;
        end
    end

    // Read (registered output)
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            rd_ptr   <= '0;
            data_out <= '0;
        end else if (rd_en && !empty) begin
            data_out <= mem[rd_ptr[$clog2(DEPTH)-1:0]];
            rd_ptr   <= rd_ptr + 1'b1;
        end
    end

endmodule
