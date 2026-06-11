// ssm_top_tb.sv
// Full integration testbench for the Ouroboros SSM core.
//
// This bench performs exact end-to-end checking against vectors generated from
// the RTL math itself:
//   - exact token count
//   - exact Q4.12 output vector match
//   - no error assertion
//   - busy asserted during processing and deasserted after completion
//   - output FIFO fully drained after reads
//
// Run gen_softplus_lut.py and gen_exp_lut.py before simulation.

`timescale 1ns/1ps
import fixed_point_pkg::*;

module ssm_top_tb;

    localparam int MAX_RESULTS = 256;

    // -----------------------------------------------------------------------
    // DUT signals
    // -----------------------------------------------------------------------
    logic        clk, rst_n;
    logic        seq_start, token_valid, busy, done, error;
    logic signed [15:0] x_in;
    logic               x_wr_en, x_fifo_full;
    logic signed [15:0] y_out;
    logic               y_rd_en, y_fifo_empty;
    logic               param_wr_en;
    logic [3:0]         param_addr;
    logic [1:0]         param_sel;
    logic signed [15:0] param_data;

    ssm_top dut (
        .clk(clk),
        .rst_n(rst_n),
        .seq_start(seq_start),
        .token_valid(token_valid),
        .busy(busy),
        .done(done),
        .error(error),
        .x_in(x_in),
        .x_wr_en(x_wr_en),
        .x_fifo_full(x_fifo_full),
        .y_out(y_out),
        .y_rd_en(y_rd_en),
        .y_fifo_empty(y_fifo_empty),
        .param_wr_en(param_wr_en),
        .param_addr(param_addr),
        .param_sel(param_sel),
        .param_data(param_data)
    );

    // -----------------------------------------------------------------------
    // Testbench storage
    // -----------------------------------------------------------------------
    logic signed [15:0] test_tokens      [0:MAX_RESULTS-1];
    logic signed [15:0] expected_outputs [0:MAX_RESULTS-1];
    logic signed [15:0] output_results   [0:MAX_RESULTS-1];

    int pass_count;
    int fail_count;
    int result_count;
    int cycle_start;
    int cycle_end;

    // -----------------------------------------------------------------------
    // Clock
    // -----------------------------------------------------------------------
    always #5 clk = ~clk;

    task tick;
        @(posedge clk);
        #1;
    endtask

    // -----------------------------------------------------------------------
    // Utility tasks
    // -----------------------------------------------------------------------
    task automatic clear_test_vectors;
        int i;
        begin
            for (i = 0; i < MAX_RESULTS; i++) begin
                test_tokens[i]      = '0;
                expected_outputs[i] = '0;
                output_results[i]   = '0;
            end
        end
    endtask

    task automatic load_param(
        input logic [1:0]  sel,
        input logic [3:0]  addr,
        input logic [15:0] data
    );
        begin
            param_sel   = sel;
            param_addr  = addr;
            param_data  = data;
            param_wr_en = 1'b1;
            tick;
            param_wr_en = 1'b0;
        end
    endtask

    task automatic load_all_params(
        input logic [15:0] a_val,
        input logic [15:0] b_val,
        input logic [15:0] c_val
    );
        int i;
        begin
            for (i = 0; i < 16; i++) begin
                load_param(2'b00, i[3:0], a_val);
                load_param(2'b01, i[3:0], b_val);
                load_param(2'b10, i[3:0], c_val);
            end
        end
    endtask

    task automatic fill_input_fifo_sequence(input int count);
        int i;
        begin
            for (i = 0; i < count; i++) begin
                x_in    = test_tokens[i];
                x_wr_en = 1'b1;
                tick;
                x_wr_en = 1'b0;
                if (x_fifo_full) begin
                    $display("FAIL  [input fifo full at token %0d]", i);
                    fail_count++;
                    @(negedge x_fifo_full);
                end
            end
        end
    endtask

    task automatic read_output_fifo;
        int timeout;
        begin
            result_count = 0;
            timeout      = 0;

            while (!y_fifo_empty && result_count < MAX_RESULTS && timeout < 10000) begin
                y_rd_en = 1'b1;
                tick;
                y_rd_en = 1'b0;

                output_results[result_count] = y_out;
                $display(
                    "  y[%0d] = %0d (Q4.12 = %.5f)",
                    result_count,
                    $signed(y_out),
                    $signed(y_out) / 4096.0
                );

                result_count++;
                timeout++;
                tick;
            end

            if (!y_fifo_empty) begin
                $display("FAIL  [output fifo did not drain within timeout]");
                fail_count++;
            end
        end
    endtask

    task automatic check_output_vector(
        input string test_name,
        input int    expected_count
    );
        int i;
        int mismatch_count;
        begin
            mismatch_count = 0;

            if (result_count == expected_count) begin
                $display("PASS  [%s output count = %0d]", test_name, result_count);
                pass_count++;
            end else begin
                $display(
                    "FAIL  [%s output count = %0d, expected %0d]",
                    test_name,
                    result_count,
                    expected_count
                );
                fail_count++;
            end

            for (i = 0; i < expected_count && i < result_count; i++) begin
                if (output_results[i] !== expected_outputs[i]) begin
                    $display(
                        "FAIL  [%s y[%0d]] got=%0d (0x%04X) expected=%0d (0x%04X)",
                        test_name,
                        i,
                        $signed(output_results[i]),
                        output_results[i],
                        $signed(expected_outputs[i]),
                        expected_outputs[i]
                    );
                    mismatch_count++;
                end
            end

            if (mismatch_count == 0 && result_count == expected_count) begin
                $display("PASS  [%s exact output vector]", test_name);
                pass_count++;
            end else begin
                $display("FAIL  [%s exact output vector mismatch count = %0d]", test_name, mismatch_count);
                fail_count++;
            end

            if (y_fifo_empty) begin
                $display("PASS  [%s output fifo empty after reads]", test_name);
                pass_count++;
            end else begin
                $display("FAIL  [%s output fifo not empty after reads]", test_name);
                fail_count++;
            end
        end
    endtask

    task automatic run_test(
        input string             test_name,
        input logic [15:0]       a_val,
        input logic [15:0]       b_val,
        input logic [15:0]       c_val,
        input int                token_count,
        input int                done_timeout_cycles
    );
        int timeout;
        bit busy_seen;
        int t;
        begin
            $display("\n============================================================");
            $display(" %s", test_name);
            $display("============================================================");

            if (!y_fifo_empty) begin
                $display("FAIL  [%s y_fifo_empty was low before start]", test_name);
                fail_count++;
            end

            load_all_params(a_val, b_val, c_val);
            fill_input_fifo_sequence(token_count);

            cycle_start = $time / 10;
            
            $display("[TB] Sending seq_start...");
            seq_start = 1'b1;
            tick;
            seq_start = 1'b0;

            // Wait for clear to finish (16 cycles + a few)
            repeat(20) tick;

            for (t = 0; t < token_count; t++) begin
                $display("[TB] Sending token_valid for token %0d...", t);
                token_valid = 1'b1;
                tick;
                token_valid = 1'b0;

                // Wait for DONE to go low (it was high from previous token or idle)
                // This ensures we don't immediately see the old DONE.
                timeout = 0;
                while (done && timeout < 100) begin
                    tick;
                    timeout++;
                end
                
                if (timeout == 100) begin
                    $display("FAIL  [%s DONE never cleared for token %0d]", test_name, t);
                    fail_count++;
                    break;
                end

                timeout   = 0;
                while (!done && !error && timeout < done_timeout_cycles) begin
                    tick;
                    busy_seen = busy_seen | busy;
                    timeout   = timeout + 1;
                end

                if (error) begin
                    $display("FAIL  [%s error flag asserted at token %0d]", test_name, t);
                    fail_count++;
                    break;
                end else if (!done) begin
                    $display("FAIL  [%s timeout waiting for done at token %0d]", test_name, t);
                    fail_count++;
                    break;
                end
                
                // Wait for done to deassert
                tick;
            end
            
            cycle_end = $time / 10;

            if (busy_seen) begin
                $display("PASS  [%s busy asserted during processing]", test_name);
                pass_count++;
            end else begin
                $display("FAIL  [%s busy never asserted]", test_name);
                fail_count++;
            end

            tick;
            tick;

            if (!busy) begin
                $display("PASS  [%s busy deasserted after completion]", test_name);
                pass_count++;
            end else begin
                $display("FAIL  [%s busy stuck high after completion]", test_name);
                fail_count++;
            end

            $display("\nReading output FIFO for %s:", test_name);
            read_output_fifo();
            check_output_vector(test_name, token_count);

            tick;
        end
    endtask

    // -----------------------------------------------------------------------
    // Test case setup tasks
    // -----------------------------------------------------------------------
    task automatic setup_test1_constant_pos;
        int i;
        begin
            clear_test_vectors();
            for (i = 0; i < 10; i++) begin
                test_tokens[i] = 16'h1000;
            end
            expected_outputs[0] = 16'h064C;
            expected_outputs[1] = 16'h098E;
            expected_outputs[2] = 16'h0B3D;
            expected_outputs[3] = 16'h0C1D;
            expected_outputs[4] = 16'h0C91;
            expected_outputs[5] = 16'h0CCD;
            expected_outputs[6] = 16'h0CEC;
            expected_outputs[7] = 16'h0CFC;
            expected_outputs[8] = 16'h0D04;
            expected_outputs[9] = 16'h0D08;
        end
    endtask

    task automatic setup_test2_zero_input;
        int i;
        begin
            clear_test_vectors();
            for (i = 0; i < 6; i++) begin
                test_tokens[i]      = 16'h0000;
                expected_outputs[i] = 16'h0000;
            end
        end
    endtask

    task automatic setup_test3_constant_neg;
        int i;
        begin
            clear_test_vectors();
            for (i = 0; i < 8; i++) begin
                test_tokens[i] = 16'hF000;
            end
            expected_outputs[0] = 16'hF9B4;
            expected_outputs[1] = 16'hF671;
            expected_outputs[2] = 16'hF4C1;
            expected_outputs[3] = 16'hF3E1;
            expected_outputs[4] = 16'hF36D;
            expected_outputs[5] = 16'hF331;
            expected_outputs[6] = 16'hF312;
            expected_outputs[7] = 16'hF302;
        end
    endtask

    task automatic setup_test4_mixed_sign;
        begin
            clear_test_vectors();
            test_tokens[0] = 16'h0800;
            test_tokens[1] = 16'hF800;
            test_tokens[2] = 16'h1000;
            test_tokens[3] = 16'hF000;
            test_tokens[4] = 16'h0400;
            test_tokens[5] = 16'hFC00;

            expected_outputs[0] = 16'hE078;
            expected_outputs[1] = 16'h1B24;
            expected_outputs[2] = 16'hC4B4;
            expected_outputs[3] = 16'h36D0;
            expected_outputs[4] = 16'hF7D4;
            expected_outputs[5] = 16'h0EA0;
        end
    endtask

    task automatic setup_test5_saturation;
        int i;
        begin
            clear_test_vectors();
            for (i = 0; i < 4; i++) begin
                test_tokens[i]      = 16'h7000;
                expected_outputs[i] = 16'h7FFF;
            end
        end
    endtask

    // -----------------------------------------------------------------------
    // Main sequence
    // -----------------------------------------------------------------------
    initial begin
        clk        = 1'b0;
        rst_n      = 1'b0;
        seq_start  = 1'b0;
        token_valid = 1'b0;
        x_wr_en    = 1'b0;
        y_rd_en    = 1'b0;
        param_wr_en = 1'b0;
        x_in       = '0;
        param_sel  = '0;
        param_addr = '0;
        param_data = '0;
        pass_count = 0;
        fail_count = 0;
        result_count = 0;

        clear_test_vectors();

        repeat(20) tick;
        rst_n = 1'b1;
        repeat(5) tick;

        setup_test1_constant_pos();
        run_test(
            "TEST 1: Constant x=+1.0, stable nominal path",
            16'hE000,
            16'h1333,
            16'h0400,
            10,
            50000
        );

        setup_test2_zero_input();
        run_test(
            "TEST 2: Zero input produces zero outputs",
            16'hE000,
            16'h1333,
            16'h0400,
            6,
            50000
        );

        setup_test3_constant_neg();
        run_test(
            "TEST 3: Constant x=-1.0 negative path",
            16'hE000,
            16'h1333,
            16'h0400,
            8,
            50000
        );

        setup_test4_mixed_sign();
        run_test(
            "TEST 4: Mixed-sign tokens and negative B",
            16'hA000,
            16'hD000,
            16'h1000,
            6,
            50000
        );

        setup_test5_saturation();
        run_test(
            "TEST 5: Saturation-heavy output path",
            16'hF800,
            16'h4000,
            16'h2000,
            4,
            50000
        );

        $display("\n============================================================");
        $display(" RESULTS: %0d passed, %0d failed", pass_count, fail_count);
        $display("============================================================");

        if (fail_count != 0) begin
            $fatal(1, "Top-level integration test failed.");
        end

        $finish;
    end

endmodule
