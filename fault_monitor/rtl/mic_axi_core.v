// mic_axi_core.v - 64x decimator + sample FIFO behind an AXI4-Lite slave (the ARM reads the microphone here).
//
//   sample / sample_valid : 12-bit XADC samples at ~961.5 kSPS (from xadc_mic, or a testbench)
//   decimation            : box-filter average of DECIM samples -> ~15.02 kHz, 14 bit (= sum / 16), identical to
//                           ouroboros_6g/mic_test/rtl/mic_stream.v (the box filter is the anti-alias filter)
//   FIFO                  : 4096 x 14 bit (273 ms of audio) so the ARM can be busy with the SSM for a while
//
//   Register map (32-bit, byte offsets from the slave base, e.g. 0x43C10000):
//     0x00 CTRL     R/W  [0] enable (samples enter the FIFO)  [1] clear (write 1: empty FIFO, zero the counters;
//                        reads 0)  [2] ramp (feed a counter, +16 per sample, instead of the microphone: link test)
//     0x04 STATUS   R    [0] alive (the XADC delivered a sample in the last ~5 ms)  [1] empty  [2] full
//                        [3] overrun (sticky, cleared by CTRL.clear)  [4] enabled  [5] ramp
//     0x08 DATA     R    pops one sample: [13:0] = sample (DC ~ 8192).  bit 31 = 1 when the FIFO was empty (no pop)
//     0x0C COUNT    R    samples in the FIFO
//     0x10 OVERRUNS R    samples dropped because the FIFO was full (saturating)
//     0x14 PEAK     R    highest FIFO fill since the last clear
//     0x18 TOTAL    R    samples written into the FIFO since the last clear (wraps)
//     0x1C ID       R    0x4D490001
`timescale 1ns / 1ps

module mic_axi_core #(
    parameter DECIM   = 64,                  // power of two
    parameter FIFO_AW = 12
) (
    input  wire        clk,
    input  wire        resetn,
    // AXI4-Lite slave
    input  wire [11:0] s_axi_awaddr,
    input  wire        s_axi_awvalid,
    output wire        s_axi_awready,
    input  wire [31:0] s_axi_wdata,
    input  wire [3:0]  s_axi_wstrb,
    input  wire        s_axi_wvalid,
    output wire        s_axi_wready,
    output wire [1:0]  s_axi_bresp,
    output reg         s_axi_bvalid,
    input  wire        s_axi_bready,
    input  wire [11:0] s_axi_araddr,
    input  wire        s_axi_arvalid,
    output wire        s_axi_arready,
    output reg  [31:0] s_axi_rdata,
    output wire [1:0]  s_axi_rresp,
    output reg         s_axi_rvalid,
    input  wire        s_axi_rready,
    // microphone samples
    input  wire [11:0] sample,
    input  wire        sample_valid
);
    localparam DW = $clog2(DECIM);
    localparam SW = 12 + DW;
    localparam [31:0] ID = 32'h4D490001;
    localparam FD = 1 << FIFO_AW;

    wire rst = ~resetn;

    // ---------------- control registers ----------------
    reg ctl_enable, ctl_ramp;
    reg clear_pulse;

    // ---------------- decimator ----------------
    reg  [SW-1:0] acc;
    reg  [DW-1:0] cnt;
    reg           frame_valid;
    reg  [13:0]   avg14;
    wire [SW-1:0] acc_next = acc + {{DW{1'b0}}, sample};

    always @(posedge clk) begin
        frame_valid <= 1'b0;
        if (rst) begin
            acc <= {SW{1'b0}};
            cnt <= {DW{1'b0}};
        end else if (sample_valid) begin
            if (cnt == DECIM - 1) begin
                avg14       <= acc_next[SW-1 -: 14];
                frame_valid <= 1'b1;
                acc         <= {SW{1'b0}};
                cnt         <= {DW{1'b0}};
            end else begin
                acc <= acc_next;
                cnt <= cnt + 1'b1;
            end
        end
    end

    // XADC watchdog (alive flag) and the ramp-mode timer (same pace as the real decimated stream)
    reg  [19:0] stall_cnt;
    wire        alive = ~stall_cnt[19];
    reg  [12:0] soft_cnt;
    reg         soft_frame;
    reg  [13:0] ramp;

    always @(posedge clk) begin
        soft_frame <= 1'b0;
        if (rst) begin
            stall_cnt <= 20'd0;
            soft_cnt  <= 13'd0;
            ramp      <= 14'd0;
        end else begin
            if (sample_valid)         stall_cnt <= 20'd0;
            else if (!stall_cnt[19])  stall_cnt <= stall_cnt + 1'b1;
            if (soft_cnt == DECIM * 104 - 1) begin
                soft_cnt   <= 13'd0;
                soft_frame <= 1'b1;
            end else begin
                soft_cnt <= soft_cnt + 1'b1;
            end
            if (soft_frame && ctl_ramp) ramp <= ramp + 14'd16;
        end
    end

    wire        push      = ctl_enable && (ctl_ramp ? soft_frame : frame_valid);
    wire [13:0] push_data = ctl_ramp ? ramp : avg14;

    // ---------------- FIFO (simple dual-port RAM, registered read) ----------------
    reg [13:0] mem [0:FD-1];
    reg [FIFO_AW:0] wptr, rptr;
    wire [FIFO_AW:0] count = wptr - rptr;
    wire empty = (count == 0);
    wire full  = (count == FD);
    reg  [13:0] rd_q;
    reg  [31:0] overruns, total;
    reg  [FIFO_AW:0] peak;
    reg         overrun_seen;

    reg         pop;                          // request from the AXI read FSM

    always @(posedge clk) begin
        if (push && !full) mem[wptr[FIFO_AW-1:0]] <= push_data;
        rd_q <= mem[rptr[FIFO_AW-1:0]];                           // BRAM read port: data for the current rptr
    end

    always @(posedge clk) begin
        if (rst || clear_pulse) begin
            wptr <= 0;
            rptr <= 0;
            overruns <= 32'd0;
            total <= 32'd0;
            peak <= 0;
            overrun_seen <= 1'b0;
        end else begin
            if (push) begin
                if (!full) begin
                    wptr  <= wptr + 1'b1;
                    total <= total + 1'b1;
                end else begin
                    overrun_seen <= 1'b1;
                    if (overruns != 32'hFFFFFFFF) overruns <= overruns + 1'b1;
                end
            end
            if (pop && !empty) rptr <= rptr + 1'b1;
            if (count > peak) peak <= count;
        end
    end

    // ---------------- AXI write channel ----------------
    wire wr_fire = s_axi_awvalid && s_axi_wvalid && !s_axi_bvalid;
    assign s_axi_awready = wr_fire;
    assign s_axi_wready  = wr_fire;
    assign s_axi_bresp   = 2'b00;
    assign s_axi_rresp   = 2'b00;

    always @(posedge clk) begin
        clear_pulse <= 1'b0;
        if (rst) begin
            ctl_enable   <= 1'b0;
            ctl_ramp     <= 1'b0;
            s_axi_bvalid <= 1'b0;
        end else begin
            if (wr_fire) begin
                s_axi_bvalid <= 1'b1;
                if (s_axi_awaddr[7:2] == 6'd0 && s_axi_wstrb[0]) begin
                    ctl_enable  <= s_axi_wdata[0];
                    ctl_ramp    <= s_axi_wdata[2];
                    clear_pulse <= s_axi_wdata[1];
                end
            end else if (s_axi_bvalid && s_axi_bready) begin
                s_axi_bvalid <= 1'b0;
            end
        end
    end

    // ---------------- AXI read channel ----------------
    // IDLE -> LATCH (decide) -> [FETCH: RAM data for a DATA pop] -> RESP (rvalid until rready)
    localparam R_IDLE = 2'd0, R_LATCH = 2'd1, R_FETCH = 2'd2, R_RESP = 2'd3;
    reg [1:0] rs;
    reg [5:0] ridx;
    assign s_axi_arready = (rs == R_IDLE);

    function [31:0] reg_value(input [5:0] idx);
        case (idx)
            6'd0: reg_value = {29'd0, ctl_ramp, 1'b0, ctl_enable};
            6'd1: reg_value = {26'd0, ctl_ramp, ctl_enable, overrun_seen, full, empty, alive};
            6'd3: reg_value = {{(31-FIFO_AW){1'b0}}, count};
            6'd4: reg_value = overruns;
            6'd5: reg_value = {{(31-FIFO_AW){1'b0}}, peak};
            6'd6: reg_value = total;
            6'd7: reg_value = ID;
            default: reg_value = 32'd0;
        endcase
    endfunction

    always @(posedge clk) begin
        pop <= 1'b0;
        if (rst) begin
            rs <= R_IDLE;
            s_axi_rvalid <= 1'b0;
            s_axi_rdata  <= 32'd0;
        end else begin
            case (rs)
                R_IDLE: if (s_axi_arvalid) begin
                    ridx <= s_axi_araddr[7:2];
                    rs   <= R_LATCH;
                end
                R_LATCH: begin
                    if (ridx == 6'd2) begin                                  // DATA
                        if (empty) begin
                            s_axi_rdata <= 32'h80000000;
                            rs <= R_RESP;
                        end else begin
                            rs <= R_FETCH;                                   // rd_q is being loaded for rptr
                        end
                    end else begin
                        s_axi_rdata <= reg_value(ridx);
                        rs <= R_RESP;
                    end
                end
                R_FETCH: begin
                    s_axi_rdata <= {18'd0, rd_q};                            // rd_q = mem[rptr] (stable: rptr unchanged)
                    pop <= 1'b1;
                    rs  <= R_RESP;
                end
                R_RESP: begin
                    s_axi_rvalid <= 1'b1;
                    if (s_axi_rvalid && s_axi_rready) begin
                        s_axi_rvalid <= 1'b0;
                        rs <= R_IDLE;
                    end
                end
            endcase
        end
    end
endmodule
