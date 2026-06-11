// discretize_unit_tb.sv
`timescale 1ns/1ps
import fixed_point_pkg::*;

module discretize_unit_tb;

    logic        clk, rst_n, start, done;
    logic signed [15:0] delta_raw, A_param, B_param, A_bar, B_bar;

    discretize_unit dut (.*);

    always #5 clk = ~clk;
    task tick; @(posedge clk); #1; endtask

    int pass_count = 0, fail_count = 0;

    // Run one discretization and wait for done
    task run_and_wait(
        input real delta_raw_r, A_r, B_r,
        output real a_bar_r, b_bar_r
    );
        delta_raw = 16'(int'(delta_raw_r * 4096.0));
        A_param   = 16'(int'(A_r        * 4096.0));
        B_param   = 16'(int'(B_r        * 4096.0));
        start = 1; tick; start = 0;
        // Wait for done (timeout 50 cycles)
        begin
            int timeout;
            timeout = 0;
            while (!done && timeout < 50) begin tick; timeout++; end
        end
        a_bar_r = $signed(A_bar) / 4096.0;
        b_bar_r = $signed(B_bar) / 4096.0;
    endtask

    function automatic real softplus_f(input real x);
        if (x > 20) return x;
        return $ln(1.0 + $exp(x));
    endfunction

    function automatic real exp_f(input real x);
        return $exp(x);
    endfunction

    task check_approx(
        input real got, exp_v, tol,
        input string desc
    );
        if ((got >= exp_v - tol) && (got <= exp_v + tol)) begin
            $display("PASS  [%s]  got=%.4f  exp=%.4f", desc, got, exp_v);
            pass_count++;
        end else begin
            $display("FAIL  [%s]  got=%.4f  exp=%.4f  tol=%.4f", desc, got, exp_v, tol);
            fail_count++;
        end
    endtask

    real a_bar_r, b_bar_r;
    real delta_r, exp_a_bar, exp_b_bar;

    initial begin
        clk = 0; rst_n = 0; start = 0;
        delta_raw = 0; A_param = 0; B_param = 0;
        repeat(4) tick;
        rst_n = 1; tick;

        // Test 1: A=-0.5, delta_raw=1.0, B=0.3
        // delta = softplus(1.0) ≈ 1.3133
        // A_bar = exp(-0.5 * 1.3133) = exp(-0.6566) ≈ 0.519
        // B_bar = 1.3133 * 0.3 ≈ 0.394
        $display("\n--- Test 1: A=-0.5, delta=1.0, B=0.3 ---");
        run_and_wait(-0.5, -0.5, 0.3, a_bar_r, b_bar_r);
        delta_r   = softplus_f(1.0);
        exp_a_bar = exp_f(-0.5 * delta_r);
        exp_b_bar = delta_r * 0.3;
        check_approx(a_bar_r, exp_a_bar, 0.08, "A_bar test1");
        check_approx(b_bar_r, exp_b_bar, 0.08, "B_bar test1");
        // A_bar must be positive and ≤ 1.0
        if (a_bar_r > 0.0 && a_bar_r <= 1.0)
            begin $display("PASS  [A_bar in (0,1]]"); pass_count++; end
        else
            begin $display("FAIL  [A_bar=%.4f not in (0,1]]", a_bar_r); fail_count++; end

        // Test 2: delta_raw = -5.0 → softplus ≈ 0.0067 → A_bar ≈ exp(~0) ≈ 1.0
        $display("\n--- Test 2: delta_raw=-5.0 (tiny delta) ---");
        run_and_wait(-5.0, -0.5, 0.3, a_bar_r, b_bar_r);
        delta_r   = softplus_f(-5.0);
        exp_a_bar = exp_f(-0.5 * delta_r);
        check_approx(a_bar_r, exp_a_bar, 0.1, "A_bar test2 (≈1.0)");

        // Test 3: delta_raw = +5.0 → softplus ≈ 5.007 → A_bar = exp(-0.5*5.007) ≈ 0.082
        $display("\n--- Test 3: delta_raw=+5.0 (large delta) ---");
        run_and_wait(5.0, -0.5, 0.3, a_bar_r, b_bar_r);
        delta_r   = softplus_f(5.0);
        exp_a_bar = exp_f(-0.5 * delta_r);
        check_approx(a_bar_r, exp_a_bar, 0.1, "A_bar test3 (≈0.082)");

        $display("\n--- Results: %0d passed, %0d failed ---", pass_count, fail_count);
        $finish;
    end

endmodule
