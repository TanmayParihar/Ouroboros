// tb_mic_axi.sv - firmware-style test of mic_axi_core: ID, decimation vs a reference, FIFO order, empty read,
// overrun counting, clear, ramp mode, alive flag.  The XADC is replaced by sample_valid pulses every 104 clocks.
`timescale 1ns / 1ps

module tb_mic_axi;
    localparam FA = 6;                      // 64-deep FIFO in the test so overruns are cheap to provoke
    localparam DECIM = 64;

    reg clk = 0, resetn = 0;
    always #5 clk = ~clk;

    reg  [11:0] aw_addr = 0, ar_addr = 0;
    reg         awvalid = 0, wvalid = 0, bready = 1, arvalid = 0, rready = 1;
    reg  [31:0] wdata = 0;
    wire        awready, wready, bvalid, arready, rvalid;
    wire [31:0] rdata;
    wire [1:0]  bresp, rresp;
    reg  [11:0] sample = 0;
    reg         sample_valid = 0;

    mic_axi_core #(.DECIM(DECIM), .FIFO_AW(FA)) dut (
        .clk(clk), .resetn(resetn),
        .s_axi_awaddr(aw_addr), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
        .s_axi_wdata(wdata), .s_axi_wstrb(4'hF), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
        .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
        .s_axi_araddr(ar_addr), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
        .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
        .sample(sample), .sample_valid(sample_valid));

    integer errors = 0, checks = 0;
    task automatic check(input string what, input integer got, input integer exp);
        checks = checks + 1;
        if (got !== exp) begin
            errors = errors + 1;
            $display("FAIL %s: got %0d (0x%0h) expected %0d (0x%0h)", what, got, got, exp, exp);
        end else $display("PASS %s = %0d", what, got);
    endtask

    // ---------------- AXI-Lite master (blocking, like the firmware's Xil_In32 / Xil_Out32) ----------------
    task automatic axi_write(input [11:0] a, input [31:0] d);
        begin
            @(posedge clk); aw_addr <= a; wdata <= d; awvalid <= 1; wvalid <= 1;
            @(posedge clk); while (!(awready && wready)) @(posedge clk);
            awvalid <= 0; wvalid <= 0;
            while (!bvalid) @(posedge clk);
            @(posedge clk);
        end
    endtask

    task automatic axi_read(input [11:0] a, output [31:0] d);
        begin
            @(posedge clk); ar_addr <= a; arvalid <= 1;
            @(posedge clk); while (!arready) @(posedge clk);
            arvalid <= 0;
            while (!rvalid) @(posedge clk);
            d = rdata;
            @(posedge clk);
        end
    endtask

    // ---------------- XADC stand-in: 1 kHz sine + a slow ramp, one sample per 104 clocks ----------------
    reg gen_on = 0;
    integer n_samples = 0, acc_ref = 0, n_exp = 0;
    integer expected [0:4095];
    real pi = 3.14159265358979;
    integer cyc = 0;

    always @(posedge clk) begin
        sample_valid <= 1'b0;
        if (gen_on) begin
            cyc <= cyc + 1;
            if (cyc == 103) begin
                cyc <= 0;
                sample <= 2048 + $rtoi(900.0 * $sin(2.0 * pi * 1000.0 * n_samples / 961538.0)) + (n_samples / 64) % 7;
                sample_valid <= 1'b1;
            end
        end
    end
    // reference decimator: take the sample the DUT sees on every valid pulse
    always @(posedge clk) if (sample_valid) begin
        n_samples = n_samples + 1;
        acc_ref = acc_ref + sample;
        if (n_samples % DECIM == 0) begin
            expected[n_exp] = acc_ref >> 4;
            n_exp = n_exp + 1;
            acc_ref = 0;
        end
    end

    reg [31:0] v;
    integer i, base;

    initial begin
        repeat (10) @(posedge clk);
        resetn = 1;
        repeat (5) @(posedge clk);

        axi_read(12'h01C, v);  check("ID", v, 32'h4D490001);
        axi_read(12'h004, v);  check("STATUS after reset: empty (alive until the 5 ms watchdog runs out)", v & 32'h3F, 32'h03);
        axi_read(12'h008, v);  check("DATA when empty has bit 31", v >> 31, 1);

        // ---- decimation, ordering ----
        gen_on = 1;
        axi_write(12'h000, 32'h1);                          // enable
        wait (n_exp >= 40);
        axi_read(12'h004, v);  check("STATUS: alive", v & 1, 1);
        axi_read(12'h00C, v);  check("COUNT near frames produced", (v >= 38 && v <= 41) ? 1 : 0, 1);
        base = n_exp;
        // drain what is there; every value must equal the reference, in order
        axi_read(12'h00C, v);
        for (i = 0; i < 30; i = i + 1) begin
            axi_read(12'h008, v);
            if (v[31]) begin errors = errors + 1; $display("FAIL unexpected empty at %0d", i); end
            else check($sformatf("sample %0d", i), v[13:0], expected[i]);
        end

        // ---- overrun: stop reading, let the 64-deep FIFO fill and overflow ----
        wait (n_exp >= 150);
        axi_read(12'h004, v);  check("STATUS: full + overrun", (v >> 2) & 3, 3);
        axi_read(12'h010, v);  check("OVERRUNS > 0", v > 0, 1);
        axi_read(12'h014, v);  check("PEAK = 64", v, 64);
        axi_write(12'h000, 32'h3);                          // enable + clear
        axi_read(12'h00C, v);  check("COUNT after clear", v, 0);
        axi_read(12'h010, v);  check("OVERRUNS after clear", v, 0);
        axi_read(12'h004, v);  check("STATUS after clear: empty, no overrun", v & 32'hF, 3);   // empty + alive, overrun cleared

        // ---- ramp mode: +16 per sample, wrap-free over a short run ----
        axi_write(12'h000, 32'h7);                          // enable + clear + ramp
        axi_write(12'h000, 32'h5);                          // enable + ramp (clear released)
        wait (dut.total >= 12);
        axi_read(12'h008, v);  base = v[13:0];
        for (i = 1; i < 10; i = i + 1) begin
            axi_read(12'h008, v);
            check($sformatf("ramp step %0d", i), (v[13:0] - base) & 14'h3FFF, 16 * i);
        end

        // ---- XADC stops -> alive drops ----
        gen_on = 0;
        repeat (600000) @(posedge clk);                     // > 5.2 ms
        axi_read(12'h004, v);  check("STATUS: not alive after the XADC stops", v & 1, 0);

        $display("RESULTS: %0d checks, %0d errors", checks, errors);
        if (errors == 0) $display("ALL PASS"); else $display("FAILED");
        $finish;
    end

    initial begin
        #200000000;
        $display("FAIL timeout");
        $finish;
    end
endmodule
