// sync_fifo_tb.sv
`timescale 1ns/1ps

module sync_fifo_tb;

    localparam WIDTH = 16;
    localparam DEPTH = 16;  // small depth for fast testing

    logic                   clk, rst_n;
    logic                   wr_en, rd_en;
    logic [WIDTH-1:0]       data_in;
    logic [WIDTH-1:0]       data_out;
    logic                   full, empty;
    logic [$clog2(DEPTH):0] count;

    sync_fifo #(.WIDTH(WIDTH), .DEPTH(DEPTH)) dut (.*);

    always #5 clk = ~clk;

    int pass_count = 0, fail_count = 0;

    task tick; @(posedge clk); #1; endtask

    task write_val(input logic [WIDTH-1:0] val);
        data_in = val; wr_en = 1; rd_en = 0;
        tick;
        wr_en = 0;
    endtask

    task read_val(output logic [WIDTH-1:0] val);
        rd_en = 1; wr_en = 0;
        tick;
        val = data_out;
        rd_en = 0;
    endtask

    task check_eq(input logic [15:0] got, exp, input string desc);
        if (got === exp) begin
            $display("PASS  [%s]  got=0x%04X", desc, got);
            pass_count++;
        end else begin
            $display("FAIL  [%s]  exp=0x%04X  got=0x%04X", desc, exp, got);
            fail_count++;
        end
    endtask

    logic [WIDTH-1:0] rval;

    initial begin
        clk = 0; rst_n = 0; wr_en = 0; rd_en = 0; data_in = 0;
        repeat(4) tick;
        rst_n = 1;
        tick;

        // Test 1: Write 10 values, read back in order
        $display("\n--- Test 1: Write/read 10 values in order ---");
        for (int i = 0; i < 10; i++) write_val(16'(i + 1));
        for (int i = 0; i < 10; i++) begin
            read_val(rval);
            check_eq(rval, 16'(i+1), $sformatf("fifo[%0d]", i));
        end

        // Test 2: Fill completely
        $display("\n--- Test 2: Fill to full ---");
        for (int i = 0; i < DEPTH; i++) write_val(16'(i));
        if (full) begin $display("PASS  [full asserted]"); pass_count++; end
        else      begin $display("FAIL  [full not asserted]"); fail_count++; end

        // Test 3: Write when full is ignored
        $display("\n--- Test 3: Write when full (ignored) ---");
        write_val(16'hDEAD);
        if (count == DEPTH[$clog2(DEPTH):0]) begin
            $display("PASS  [count unchanged after overflow write]"); pass_count++;
        end else begin
            $display("FAIL  [count changed: %0d]", count); fail_count++;
        end

        // Test 4: Drain completely
        $display("\n--- Test 4: Drain to empty ---");
        for (int i = 0; i < DEPTH; i++) begin rd_en = 1; tick; rd_en = 0; end
        if (empty) begin $display("PASS  [empty asserted]"); pass_count++; end
        else       begin $display("FAIL  [empty not asserted]"); fail_count++; end

        // Test 5: Read when empty ignored
        $display("\n--- Test 5: Read when empty (ignored) ---");
        rd_en = 1; tick; rd_en = 0;
        if (empty) begin $display("PASS  [still empty after underflow read]"); pass_count++; end
        else       begin $display("FAIL  [not empty]"); fail_count++; end

        // Test 6: Simultaneous read+write (passthrough)
        $display("\n--- Test 6: Simultaneous read+write ---");
        write_val(16'hABCD);
        wr_en = 1; rd_en = 1; data_in = 16'h1234;
        tick;
        wr_en = 0; rd_en = 0;
        // At this point data_out should be 16'hABCD (first value written)
        check_eq(data_out, 16'hABCD, "simultaneous rw");

        // Test 7: Reset mid-operation
        $display("\n--- Test 7: Reset mid-operation ---");
        write_val(16'hBEEF); write_val(16'hCAFE);
        rst_n = 0; tick; rst_n = 1; tick;
        if (empty && count == 0) begin
            $display("PASS  [reset clears FIFO]"); pass_count++;
        end else begin
            $display("FAIL  [FIFO not cleared: empty=%b count=%0d]", empty, count); fail_count++;
        end

        $display("\n--- Results: %0d passed, %0d failed ---", pass_count, fail_count);
        $finish;
    end

endmodule
