// bram_tdp.sv
// True Dual-Port BRAM for hidden state h[0..N-1].
// Both ports can read and write. Port A has priority on same-address conflicts.
// Infers Xilinx BRAM. No reset on memory array.

`timescale 1ns/1ps

module bram_tdp #(
    parameter int WIDTH      = 16,
    parameter int DEPTH      = 16,
    parameter int ADDR_WIDTH = $clog2(DEPTH)
) (
    input  logic                  clk,
    // Port A
    input  logic                  en_a,
    input  logic                  wr_en_a,
    input  logic [ADDR_WIDTH-1:0] addr_a,
    input  logic [WIDTH-1:0]      data_in_a,
    output logic [WIDTH-1:0]      data_out_a,
    // Port B
    input  logic                  en_b,
    input  logic                  wr_en_b,
    input  logic [ADDR_WIDTH-1:0] addr_b,
    input  logic [WIDTH-1:0]      data_in_b,
    output logic [WIDTH-1:0]      data_out_b
);

    logic [WIDTH-1:0] mem [0:DEPTH-1];

    initial begin
        for (int i = 0; i < DEPTH; i++) mem[i] = '0;
    end

    // Port A — write-first, Port A wins on same-address conflict
    always_ff @(posedge clk) begin
        if (en_a) begin
            if (wr_en_a)
                mem[addr_a] <= data_in_a;
            data_out_a <= mem[addr_a];
        end
    end

    // Port B — write-first, but Port A wins if both write same address same cycle
    always_ff @(posedge clk) begin
        if (en_b) begin
            if (wr_en_b && !(wr_en_a && en_a && (addr_a == addr_b)))
                mem[addr_b] <= data_in_b;
            data_out_b <= mem[addr_b];
        end
    end

endmodule
