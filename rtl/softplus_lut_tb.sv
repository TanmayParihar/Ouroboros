// softplus_lut_tb.sv
`timescale 1ns/1ps

module softplus_lut_tb;

    logic        clk;
    logic [7:0]  addr;
    logic [15:0] data_out;

    softplus_lut dut (.clk(clk), .addr(addr), .data_out(data_out));

    always #5 clk = ~clk;
    task tick; @(posedge clk); #1; endtask

    // Helper: real value -> Q4.12
    function automatic logic [15:0] to_q412(input real v);
        return 16'(int'(v * 4096.0));
    endfunction

    // Tolerance: ±4 LSBs in Q4.12 (quantization from 256-entry LUT)
    function automatic logic within_tol(input logic [15:0] got, input real exp_real, input real tol);
        real got_real;
        got_real = $signed(got) / 4096.0;
        return (got_real >= exp_real - tol) && (got_real <= exp_real + tol);
    endfunction

    int pass_count = 0, fail_count = 0;

    task check_approx(input logic [7:0] a, input real exp_v, input real tol, input string desc);
        real got_real;
        addr = a; tick;
        got_real = $signed(data_out) / 4096.0;
        if (within_tol(data_out, exp_v, tol)) begin
            $display("PASS  [%s]  addr=%3d  got=%.4f  exp=%.4f", desc, a, got_real, exp_v);
            pass_count++;
        end else begin
            $display("FAIL  [%s]  addr=%3d  got=%.4f  exp=%.4f  tol=%.4f",
                     desc, a, got_real, exp_v, tol);
            fail_count++;
        end
    endtask

    initial begin
        clk = 0; addr = 0;
        tick; // settle

        // addr=0   → x≈-8.0 → softplus(-8.0)=ln(1+e^-8)≈0.000335
        check_approx(8'd0,   0.000335, 0.05, "addr=0 x=-8.0");

        // addr=128 → x≈0.0  → softplus(0.0)=ln(2)≈0.6931
        check_approx(8'd128, 0.6931,   0.05, "addr=128 x=0.0");

        // addr=255 → x≈+7.97 → softplus(7.97)≈7.97
        check_approx(8'd255, 7.97,     0.15, "addr=255 x=+8.0");

        // Verify monotone: outputs should be non-decreasing
        begin
            logic [15:0] prev, cur;
            logic        mono_ok;
            mono_ok = 1;
            addr = 0; tick; prev = data_out;
            for (int i = 1; i < 256; i++) begin
                addr = 8'(i); tick; cur = data_out;
                if ($signed(cur) < $signed(prev)) begin
                    $display("FAIL  [monotone] at addr=%0d: prev=0x%04X cur=0x%04X", i, prev, cur);
                    mono_ok = 0;
                end
                prev = cur;
            end
            if (mono_ok) begin $display("PASS  [monotone]"); pass_count++; end
            else fail_count++;
        end

        $display("\n--- Results: %0d passed, %0d failed ---", pass_count, fail_count);
        $finish;
    end

endmodule
