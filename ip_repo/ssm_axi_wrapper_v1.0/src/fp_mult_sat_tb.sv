// fp_mult_sat_tb.sv
`timescale 1ns/1ps
import fixed_point_pkg::*;

module fp_mult_sat_tb;

    logic        clk, rst_n, valid_in, valid_out, overflow;
    logic signed [15:0] a, b, result;

    fp_mult_sat dut (.*);
    always #5 clk = ~clk;
    task tick; @(posedge clk); #1; endtask

    int pass_count = 0, fail_count = 0;

    // Apply inputs, wait 1 cycle, check result
    task check(
        input logic signed [15:0] a_in, b_in, exp_result,
        input logic exp_ovf,
        input string desc
    );
        a = a_in; b = b_in; valid_in = 1;
        tick; valid_in = 0;
        if (result === exp_result && overflow === exp_ovf) begin
            $display("PASS  [%s]  a=%0d b=%0d → res=%0d (0x%04X) ovf=%b",
                     desc, $signed(a_in), $signed(b_in), $signed(result), result, overflow);
            pass_count++;
        end else begin
            $display("FAIL  [%s]  a=%0d b=%0d → exp=0x%04X/ovf=%b  got=0x%04X/ovf=%b",
                     desc, $signed(a_in), $signed(b_in), exp_result, exp_ovf, result, overflow);
            fail_count++;
        end
    endtask

    initial begin
        clk = 0; rst_n = 0; a = 0; b = 0; valid_in = 0;
        tick; tick;
        rst_n = 1; tick;

        // 1.0 * 1.0 = 1.0  Q4.12: 4096*4096 → product[27:12]=4096
        check(16'sd4096, 16'sd4096, 16'sd4096, 0, "1.0*1.0=1.0");

        // 0.5 * 2.0 = 1.0  0.5=2048, 2.0=8192
        check(16'sd2048, 16'sd8192, 16'sd4096, 0, "0.5*2.0=1.0");

        // -1.0 * 1.0 = -1.0
        check(-16'sd4096, 16'sd4096, -16'sd4096, 0, "-1.0*1.0=-1.0");

        // 0.9375 * 1.5 = 1.40625  → 0.9375=3840, 1.5=6144 → 1.40625=5760
        check(16'sd3840, 16'sd6144, 16'sd5760, 0, "0.9375*1.5=1.40625");

        // 7.999 * 7.999 → positive overflow → 0x7FFF
        check(16'sh7FFF, 16'sh7FFF, 16'sh7FFF, 1, "7.999*7.999 pos overflow");

        // -8.0 * 2.0 → negative overflow → 0x8000
        check(16'sh8000, 16'sd8192, 16'sh8000, 1, "-8.0*2.0 neg overflow");

        // 0 * anything = 0
        check(16'sd0, 16'sd12345, 16'sd0, 0, "0*x=0");

        // Very small: 1 * 1 (0.000244 * 0.000244 ≈ 0)
        check(16'sd1, 16'sd1, 16'sd0, 0, "tiny*tiny≈0");

        // Verify valid_out timing: valid_in→valid_out is 1 cycle
        a = 16'sd4096; b = 16'sd4096; valid_in = 1;
        @(posedge clk); #1;
        valid_in = 0;
        if (valid_out) begin
            $display("PASS  [valid_out 1-cycle latency]");
            pass_count++;
        end else begin
            $display("FAIL  [valid_out not asserted after 1 cycle]");
            fail_count++;
        end

        $display("\n--- Results: %0d passed, %0d failed ---", pass_count, fail_count);
        $finish;
    end

endmodule
