// bram_tdp_tb.sv
`timescale 1ns/1ps

module bram_tdp_tb;

    localparam WIDTH = 16;
    localparam DEPTH = 16;

    logic                       clk;
    logic                       en_a, wr_en_a, en_b, wr_en_b;
    logic [$clog2(DEPTH)-1:0]   addr_a, addr_b;
    logic [WIDTH-1:0]           data_in_a, data_out_a, data_in_b, data_out_b;

    bram_tdp #(.WIDTH(WIDTH), .DEPTH(DEPTH)) dut (.*);

    always #5 clk = ~clk;
    task tick; @(posedge clk); #1; endtask

    int pass_count = 0, fail_count = 0;
    task check_eq(input logic [WIDTH-1:0] got, exp, input string desc);
        if (got === exp) begin $display("PASS  [%s]", desc); pass_count++; end
        else begin $display("FAIL  [%s]  exp=0x%04X got=0x%04X", desc, exp, got); fail_count++; end
    endtask

    initial begin
        clk = 0;
        {en_a, wr_en_a, en_b, wr_en_b} = 4'b0000;
        {data_in_a, data_in_b} = '0;
        {addr_a, addr_b} = '0;

        // Test 1: Write via port A, read via port B
        $display("\n--- Test 1: Write A, read B ---");
        addr_a = 4'd3; data_in_a = 16'hCAFE; en_a = 1; wr_en_a = 1; tick;
        en_a = 0; wr_en_a = 0;
        addr_b = 4'd3; en_b = 1; tick; en_b = 0;
        check_eq(data_out_b, 16'hCAFE, "write A read B");

        // Test 2: Write via port B, read via port A
        $display("\n--- Test 2: Write B, read A ---");
        addr_b = 4'd7; data_in_b = 16'hDEAD; en_b = 1; wr_en_b = 1; tick;
        en_b = 0; wr_en_b = 0;
        addr_a = 4'd7; en_a = 1; tick; en_a = 0;
        check_eq(data_out_a, 16'hDEAD, "write B read A");

        // Test 3: Both write same address — A wins
        $display("\n--- Test 3: Simultaneous write same addr, A wins ---");
        addr_a = 4'd5; data_in_a = 16'hAAAA; en_a = 1; wr_en_a = 1;
        addr_b = 4'd5; data_in_b = 16'h5555; en_b = 1; wr_en_b = 1;
        tick; en_a = 0; wr_en_a = 0; en_b = 0; wr_en_b = 0;
        // Read back via A
        addr_a = 4'd5; en_a = 1; tick; en_a = 0;
        check_eq(data_out_a, 16'hAAAA, "A wins same-addr conflict");

        // Test 4: Simultaneous read from both ports at different addresses
        $display("\n--- Test 4: Simultaneous reads different addresses ---");
        // Write known values
        addr_a = 4'd1; data_in_a = 16'h0001; en_a = 1; wr_en_a = 1; tick; en_a = 0; wr_en_a = 0;
        addr_b = 4'd2; data_in_b = 16'h0002; en_b = 1; wr_en_b = 1; tick; en_b = 0; wr_en_b = 0;
        // Simultaneous read
        addr_a = 4'd1; en_a = 1; addr_b = 4'd2; en_b = 1;
        tick; en_a = 0; en_b = 0;
        check_eq(data_out_a, 16'h0001, "sim read port A");
        check_eq(data_out_b, 16'h0002, "sim read port B");

        $display("\n--- Results: %0d passed, %0d failed ---", pass_count, fail_count);
        $finish;
    end

endmodule
