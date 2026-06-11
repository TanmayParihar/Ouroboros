// bram_sdp_tb.sv
`timescale 1ns/1ps

module bram_sdp_tb;

    localparam WIDTH = 16;
    localparam DEPTH = 16;

    logic                       clk;
    logic                       wr_en_a;
    logic [$clog2(DEPTH)-1:0]   addr_a, addr_b;
    logic [WIDTH-1:0]           data_in_a, data_out_b;
    logic                       en_b;

    bram_sdp #(.WIDTH(WIDTH), .DEPTH(DEPTH)) dut (.*);

    always #5 clk = ~clk;
    task tick; @(posedge clk); #1; endtask

    int pass_count = 0, fail_count = 0;
    task check_eq(input logic [WIDTH-1:0] got, exp, input string desc);
        if (got === exp) begin $display("PASS  [%s]", desc); pass_count++; end
        else begin $display("FAIL  [%s]  exp=0x%04X got=0x%04X", desc, exp, got); fail_count++; end
    endtask

    initial begin
        clk = 0; wr_en_a = 0; en_b = 0; addr_a = 0; addr_b = 0; data_in_a = 0;

        // Test 1: Write 0..15 to addresses 0..15, read back
        $display("\n--- Test 1: Write/read addresses 0..15 ---");
        for (int i = 0; i < DEPTH; i++) begin
            addr_a = i[$clog2(DEPTH)-1:0]; data_in_a = 16'(i * 10 + 1); wr_en_a = 1;
            tick; wr_en_a = 0;
        end
        en_b = 1;
        for (int i = 0; i < DEPTH; i++) begin
            addr_b = i[$clog2(DEPTH)-1:0]; tick;
            check_eq(data_out_b, 16'(i * 10 + 1), $sformatf("rd addr %0d", i));
        end
        en_b = 0;

        // Test 2: Simultaneous read and write same address
        $display("\n--- Test 2: Simultaneous R/W same address ---");
        addr_a = 4'h5; data_in_a = 16'hBEEF; wr_en_a = 1;
        addr_b = 4'h5; en_b = 1;
        tick; wr_en_a = 0; en_b = 0;
        // write-first: read should see new value
        check_eq(data_out_b, 16'hBEEF, "write-first same addr");

        // Test 3: en_b low — output holds previous value
        $display("\n--- Test 3: en_b=0 holds output ---");
        en_b = 0; addr_b = 4'h0; tick;
        // data_out_b should still be 16'hBEEF (previous)
        check_eq(data_out_b, 16'hBEEF, "en_b=0 holds");

        $display("\n--- Results: %0d passed, %0d failed ---", pass_count, fail_count);
        $finish;
    end

endmodule
