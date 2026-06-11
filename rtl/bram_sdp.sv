// bram_sdp.sv
// Simple Dual-Port BRAM: one read port (B), one write port (A).
// Used to store SSM parameters A, B, C. Infers Xilinx BRAM.
// No reset on memory array (prevents BRAM inference on Xilinx).

`timescale 1ns/1ps

module bram_sdp #(
    parameter int    WIDTH      = 16,
    parameter int    DEPTH      = 16,
    parameter int    ADDR_WIDTH = $clog2(DEPTH),
    parameter        INIT_FILE  = ""
) (
    input  logic                  clk,
    // Port A — write
    input  logic                  wr_en_a,
    input  logic [ADDR_WIDTH-1:0] addr_a,
    input  logic [WIDTH-1:0]      data_in_a,
    // Port B — read (1 cycle latency)
    input  logic                  en_b,
    input  logic [ADDR_WIDTH-1:0] addr_b,
    output logic [WIDTH-1:0]      data_out_b
);

    logic [WIDTH-1:0] mem [0:DEPTH-1];

    // Optional initialization from hex file
    initial begin
        if (INIT_FILE != "") begin
            $readmemh(INIT_FILE, mem);
        end else begin
            for (int i = 0; i < DEPTH; i++) mem[i] = '0;
        end
    end

    // Write-first: write happens first; simultaneous read sees new value
    always_ff @(posedge clk) begin
        if (wr_en_a)
            mem[addr_a] <= data_in_a;
        if (en_b)
            data_out_b <= mem[addr_b];
    end

endmodule
