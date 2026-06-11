// output_unit_tb.sv
`timescale 1ns/1ps
import fixed_point_pkg::*;

module output_unit_tb;

    logic        clk, rst_n, start, y_valid, done;
    logic signed [15:0] y_out;

    // h and C BRAM interfaces
    logic [3:0]         h_addr, c_addr;
    logic               h_rd_en, c_rd_en;
    logic signed [15:0] h_data, c_data;

    // Simulated BRAMs
    logic signed [15:0] h_mem[16], c_mem[16];

    // BRAM simulation (1-cycle latency)
    always_ff @(posedge clk) begin
        if (h_rd_en) h_data <= h_mem[h_addr];
        if (c_rd_en) c_data <= c_mem[c_addr];
    end

    output_unit dut (
        .clk      (clk),
        .rst_n    (rst_n),
        .start    (start),
        .h_addr   (h_addr),
        .h_rd_en  (h_rd_en),
        .h_data   (h_data),
        .c_addr   (c_addr),
        .c_rd_en  (c_rd_en),
        .c_data   (c_data),
        .y_out    (y_out),
        .y_valid  (y_valid),
        .done     (done)
    );

    always #5 clk = ~clk;
    task tick; @(posedge clk); #1; endtask

    int pass_count = 0, fail_count = 0;
    task check_approx(input real got, exp_v, tol, input string desc);
        if (got >= exp_v - tol && got <= exp_v + tol) begin
            $display("PASS  [%s]  got=%.5f  exp=%.5f", desc, got, exp_v);
            pass_count++;
        end else begin
            $display("FAIL  [%s]  got=%.5f  exp=%.5f  tol=%.4f", desc, got, exp_v, tol);
            fail_count++;
        end
    endtask

    task run_and_wait;
        start = 1; tick; start = 0;
        begin int timeout = 0;
            while (!done && timeout < 200) begin tick; timeout++; end
        end
    endtask

    real y_real;

    initial begin
        clk = 0; rst_n = 0; start = 0;
        h_data = 0; c_data = 0;
        repeat(4) tick;
        rst_n = 1; tick;

        // Test 1: C=[1,0,...,0], h=[0.5, 0.3, ...] → y = 0.5
        $display("\n--- Test 1: C[0]=1, h[0]=0.5 → y=0.5 ---");
        for (int i = 0; i < 16; i++) begin
            c_mem[i] = (i == 0) ? 16'sd4096 : 16'sd0;   // C[0]=1.0
            h_mem[i] = (i == 0) ? 16'sd2048 : 16'sd1229; // h[0]=0.5
        end
        run_and_wait;
        y_real = $signed(y_out) / 4096.0;
        check_approx(y_real, 0.5, 0.002, "y=C[0]*h[0]=0.5");

        // Test 2: C=[1,...,1], h=[0.0625,...] → y = 16*0.0625 = 1.0
        $display("\n--- Test 2: C=all 1, h=all 0.0625 → y=1.0 ---");
        for (int i = 0; i < 16; i++) begin
            c_mem[i] = 16'sd4096;   // 1.0
            h_mem[i] = 16'sd256;    // 0.0625
        end
        run_and_wait;
        y_real = $signed(y_out) / 4096.0;
        check_approx(y_real, 1.0, 0.005, "y=16*0.0625=1.0");

        // Test 3: Known values C=[0.5,...,0.5], h=[0.25,...,0.25] → y=16*0.125=2.0
        $display("\n--- Test 3: C=0.5, h=0.25 → y=16*0.125=2.0 ---");
        for (int i = 0; i < 16; i++) begin
            c_mem[i] = 16'sd2048;  // 0.5
            h_mem[i] = 16'sd1024;  // 0.25
        end
        run_and_wait;
        y_real = $signed(y_out) / 4096.0;
        check_approx(y_real, 2.0, 0.01, "y=16*0.125=2.0");

        // Test 4: Large values — accumulator stress test (should saturate if overflow)
        $display("\n--- Test 4: Saturation stress (large values) ---");
        for (int i = 0; i < 16; i++) begin
            c_mem[i] = 16'sh7FFF;   // +7.999 Q4.12
            h_mem[i] = 16'sh7FFF;
        end
        run_and_wait;
        y_real = $signed(y_out) / 4096.0;
        // Should saturate to +7.999
        if ($signed(y_out) == 16'sh7FFF) begin
            $display("PASS  [saturation to +7.999]"); pass_count++;
        end else begin
            $display("FAIL  [expected 7FFF, got 0x%04X]", y_out); fail_count++;
        end

        $display("\n--- Results: %0d passed, %0d failed ---", pass_count, fail_count);
        $finish;
    end

endmodule
