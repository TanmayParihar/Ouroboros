// format_conv_tb.sv
// Testbench for format_conv module.

`timescale 1ns/1ps
import fixed_point_pkg::*;

module format_conv_tb;

    logic signed [31:0] data_in;
    logic signed [15:0] data_out;
    logic               overflow;

    format_conv dut (
        .data_in  (data_in),
        .data_out (data_out),
        .overflow (overflow)
    );

    int pass_count, fail_count;

    task automatic check(
        input logic signed [31:0] in,
        input logic signed [15:0] exp_out,
        input logic               exp_ovf,
        input string              desc
    );
        data_in = in;
        #1;
        if (data_out === exp_out && overflow === exp_ovf) begin
            $display("PASS  [%s]  in=0x%08X  out=0x%04X  ovf=%b",
                     desc, in, data_out, overflow);
            pass_count++;
        end else begin
            $display("FAIL  [%s]  in=0x%08X  exp=0x%04X/ovf=%b  got=0x%04X/ovf=%b",
                     desc, in, exp_out, exp_ovf, data_out, overflow);
            fail_count++;
        end
    endtask

    initial begin
        pass_count = 0;
        fail_count = 0;

        // Normal small positive value
        // 32'h0000_1800 = 6144 in Q8.24
        // bits[27:12] = 32'h00001800 >> 12 = 6144 >> 12 = 1  (0x0001)
        // guard bits[31:27] = 5'b00000 → no overflow
        check(32'h0000_1800, 16'h0001, 1'b0, "small positive");

        // Zero
        check(32'h0000_0000, 16'h0000, 1'b0, "zero");

        // Max positive: should saturate
        check(32'h7FFF_FFFF, 16'h7FFF, 1'b1, "max positive sat");

        // Max negative: should saturate
        check(32'h8000_0000, 16'h8000, 1'b1, "max negative sat");

        // Value exactly at positive boundary (no overflow)
        // Q4.12 max = 0x7FFF in bits[27:12], sign-extended zeros above
        // data_in = 32'h07FFF000 → bits[31:27]=5'b00000 → no overflow
        // bits[27:12] = 0x7FFF
        check(32'h07FFF000, 16'h7FFF, 1'b0, "pos boundary no-overflow");

        // Negative value within range
        // Q4.12 = -1.0 = 16'hF000 → stored at bits[27:12]
        // In Q8.24: -1.0 = -16777216 = 32'hFF000000
        // bits[31:27] = 5'b11111 → no overflow
        // bits[27:12] = 32'hFF000000 >> 12 = 0xFFF00 & 0xFFFF = 0xF000
        check(32'hFF000000, 16'hF000, 1'b0, "negative within range");

        // Another normal: 0.5 in Q8.24 = 0x00800000
        // bits[31:27]=5'b00000, bits[27:12] = 0x0800
        check(32'h00800000, 16'h0800, 1'b0, "0.5 in Q4.12");

        $display("\n--- Results: %0d passed, %0d failed ---", pass_count, fail_count);
        $finish;
    end

endmodule
