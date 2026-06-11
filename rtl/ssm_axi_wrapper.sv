// ssm_axi_wrapper.sv
// AXI4-Lite slave wrapper for the Ouroboros SSM IP core.
//
// Register Map (byte addresses, 32-bit words):
//
//   Offset  Name         R/W  Description
//   ------  -----------  ---  -----------------------------------------------
//   0x00    CTRL          W   bit[0] = start     (write-1-to-pulse)
//                             bit[1] = clear     (write-1-to-pulse: soft-resets
//                                                 SSM, clears done/error latches
//                                                 and seq/cycle counters)
//   0x04    STATUS        R   bit[0] = busy
//                             bit[1] = done      (sticky, cleared by CTRL[1])
//                             bit[2] = error     (sticky, cleared by CTRL[1])
//                             bit[3] = x_fifo_full
//                             bit[4] = y_fifo_empty
//   0x08    X_DATA        W   [15:0] write one Q4.12 token to input FIFO
//                             (silently dropped when FIFO full)
//   0x0C    Y_DATA        R   [15:0] read one Q4.12 token from output FIFO
//                             (returns 0 when FIFO empty)
//   0x10    PARAM_DATA    W   [15:0] = param_data (Q2.14)
//                             [19:16]= param_addr (0-15)
//                             [21:20]= param_sel  (0=A, 1=B, 2=C)
//   0x14    SEQ_COUNT     R   [31:0] output tokens consumed since last start
//   0x18    CYCLE_COUNT   R   [31:0] clock cycles from start to done/error
//
// AXI-Lite notes:
//   - Write address and write data channels are accepted independently.
//   - Write response is always OKAY (2'b00).
//   - Y_DATA reads incur one extra clock cycle (FIFO has registered output).
//   - Reads from write-only registers return 0x00000000.
//   - WSTRB byte enables are honoured on the latched write data.
//
// Timing:
//   - All logic is clocked on S_AXI_ACLK.
//   - ssm_rst_n = S_AXI_ARESETN & ~soft_reset.
//     A CTRL[1]=1 write pulses soft_reset for exactly one clock cycle,
//     resetting ssm_top synchronously without toggling the AXI reset.

`timescale 1ns / 1ps

module ssm_axi_wrapper #(
    parameter integer C_S_AXI_DATA_WIDTH = 32,
    parameter integer C_S_AXI_ADDR_WIDTH = 7    // 2^7 = 128 bytes, covers 0x00..0x7F
) (
    // ----------------------------------------------------------------
    // AXI4-Lite Slave Interface
    // ----------------------------------------------------------------
    input  logic                                       S_AXI_ACLK,
    input  logic                                       S_AXI_ARESETN,
    // Write address channel
    input  logic [C_S_AXI_ADDR_WIDTH-1:0]             S_AXI_AWADDR,
    input  logic [2:0]                                 S_AXI_AWPROT,
    input  logic                                       S_AXI_AWVALID,
    output logic                                       S_AXI_AWREADY,
    // Write data channel
    input  logic [C_S_AXI_DATA_WIDTH-1:0]             S_AXI_WDATA,
    input  logic [(C_S_AXI_DATA_WIDTH/8)-1:0]         S_AXI_WSTRB,
    input  logic                                       S_AXI_WVALID,
    output logic                                       S_AXI_WREADY,
    // Write response channel
    output logic [1:0]                                 S_AXI_BRESP,
    output logic                                       S_AXI_BVALID,
    input  logic                                       S_AXI_BREADY,
    // Read address channel
    input  logic [C_S_AXI_ADDR_WIDTH-1:0]             S_AXI_ARADDR,
    input  logic [2:0]                                 S_AXI_ARPROT,
    input  logic                                       S_AXI_ARVALID,
    output logic                                       S_AXI_ARREADY,
    // Read data channel
    output logic [C_S_AXI_DATA_WIDTH-1:0]             S_AXI_RDATA,
    output logic [1:0]                                 S_AXI_RRESP,
    output logic                                       S_AXI_RVALID,
    input  logic                                       S_AXI_RREADY
);

    // ================================================================
    // Register address constants (bits [4:2] select the register;
    // bits [1:0] are the intra-word byte offset, ignored for decode)
    // ================================================================
    localparam logic [4:0] REG_CTRL        = 5'h00;
    localparam logic [4:0] REG_STATUS      = 5'h04;
    localparam logic [4:0] REG_X_DATA      = 5'h08;
    localparam logic [4:0] REG_Y_DATA      = 5'h0C;
    localparam logic [4:0] REG_PARAM_DATA  = 5'h10;
    localparam logic [4:0] REG_SEQ_COUNT   = 5'h14;
    localparam logic [4:0] REG_CYCLE_COUNT = 5'h18;

    // ================================================================
    // SSM core wires
    // ================================================================
    logic        ssm_rst_n;
    logic        ssm_seq_start;
    logic        ssm_token_valid;
    logic        ssm_busy;
    logic        ssm_done;
    logic        ssm_error;
    logic [15:0] ssm_x_in;
    logic        ssm_x_wr_en;
    logic        ssm_x_fifo_full;
    logic [15:0] ssm_y_out;
    logic        ssm_y_rd_en;
    logic        ssm_y_fifo_empty;
    logic        ssm_param_wr_en;
    logic  [3:0] ssm_param_addr;
    logic  [1:0] ssm_param_sel;
    logic [15:0] ssm_param_data;

    // AXI h read interface (debug)
    logic [3:0]  ssm_axi_h_addr;
    logic        ssm_axi_h_rd_en;
    logic [15:0] ssm_axi_h_rd_data;

    // ================================================================
    // AXI Write Channel
    // Independent acceptance of address and data channels.
    // write_fire is a one-cycle combinational pulse when both are ready.
    // ================================================================
    logic        aw_valid;     // write address latched and waiting
    logic  [4:0] aw_addr;      // latched write address
    logic        w_valid;      // write data latched and waiting
    logic [31:0] w_data;       // latched write data (WSTRB applied)

    // One-cycle combinational strobe: both address and data are present
    logic write_fire;
    assign write_fire = aw_valid & w_valid;

    logic [6:0] safe_awaddr;
    assign safe_awaddr = 7'(S_AXI_AWADDR);

    // Accept write address
    always_ff @(posedge S_AXI_ACLK) begin
        if (!S_AXI_ARESETN) begin
            S_AXI_AWREADY <= 1'b1;
            aw_valid      <= 1'b0;
            aw_addr       <= '0;
        end else if (S_AXI_AWVALID && S_AXI_AWREADY) begin
            aw_addr       <= safe_awaddr[4:0];
            aw_valid      <= 1'b1;
            S_AXI_AWREADY <= 1'b0;
        end else if (write_fire) begin
            aw_valid      <= 1'b0;
            S_AXI_AWREADY <= 1'b1;
        end
    end

    // Accept write data (with byte-enable masking)
    always_ff @(posedge S_AXI_ACLK) begin
        if (!S_AXI_ARESETN) begin
            S_AXI_WREADY <= 1'b1;
            w_valid      <= 1'b0;
            w_data       <= '0;
        end else if (S_AXI_WVALID && S_AXI_WREADY) begin
            w_valid      <= 1'b1;
            S_AXI_WREADY <= 1'b0;
            // Apply WSTRB byte enables
            for (int i = 0; i < C_S_AXI_DATA_WIDTH/8; i++) begin
                if (S_AXI_WSTRB[i])
                    w_data[i*8 +: 8] <= S_AXI_WDATA[i*8 +: 8];
            end
        end else if (write_fire) begin
            w_valid      <= 1'b0;
            S_AXI_WREADY <= 1'b1;
        end
    end

    // Write response
    always_ff @(posedge S_AXI_ACLK) begin
        if (!S_AXI_ARESETN) begin
            S_AXI_BVALID <= 1'b0;
            S_AXI_BRESP  <= 2'b00;
        end else if (write_fire) begin
            S_AXI_BVALID <= 1'b1;
            S_AXI_BRESP  <= 2'b00;   // OKAY
        end else if (S_AXI_BVALID && S_AXI_BREADY) begin
            S_AXI_BVALID <= 1'b0;
        end
    end

    // ================================================================
    // Write execution — combinational SSM strobes derived from write_fire
    //
    // write_fire is high for exactly one clock cycle (aw_valid & w_valid
    // are both cleared at the same clock edge), so these combinational
    // signals also pulse for exactly one cycle.  ssm_top latches them
    // synchronously on its own clock edge.
    // ================================================================
    logic soft_reset;   // one-cycle pulse: resets SSM + clears counters

    assign ssm_seq_start   = write_fire & (aw_addr == REG_CTRL)       & w_data[0];
    assign ssm_token_valid = write_fire & (aw_addr == REG_CTRL)       & w_data[2];
    assign soft_reset      = write_fire & (aw_addr == REG_CTRL)       & w_data[1];
    assign ssm_x_wr_en     = write_fire & (aw_addr == REG_X_DATA)     & ~ssm_x_fifo_full;
    assign ssm_param_wr_en = write_fire & (aw_addr == REG_PARAM_DATA);

    // SSM data signals: valid only when the matching strobe is high
    assign ssm_x_in      = w_data[15:0];
    assign ssm_param_data = w_data[15:0];
    assign ssm_param_addr = w_data[19:16];
    assign ssm_param_sel  = w_data[21:20];

    // Soft-reset drives SSM reset; hard AXI reset also resets everything
    assign ssm_rst_n = S_AXI_ARESETN & ~soft_reset;

    logic [6:0] safe_araddr;
    assign safe_araddr = 7'(S_AXI_ARADDR);

    // AXI h read signals
    assign ssm_axi_h_addr  = safe_araddr[5:2];
    assign ssm_axi_h_rd_en = S_AXI_ARVALID && S_AXI_ARREADY && safe_araddr[6];

    // ================================================================
    // Status latches and performance counters
    // ================================================================
    logic        done_latch;
    logic        error_latch;
    logic [31:0] seq_count;
    logic [31:0] cycle_count;
    logic        cycle_running;

    always_ff @(posedge S_AXI_ACLK) begin
        if (!S_AXI_ARESETN || soft_reset) begin
            done_latch    <= 1'b0;
            error_latch   <= 1'b0;
            seq_count     <= 32'h0;
            cycle_count   <= 32'h0;
            cycle_running <= 1'b0;
        end else begin
            // Sticky done / error capture (level-triggered for one cycle)
            if (ssm_done)  done_latch  <= 1'b1;
            if (ssm_error) error_latch <= 1'b1;

            // start: reset counters and begin benchmarking
            if (ssm_seq_start) begin
                seq_count     <= 32'h0;
                cycle_count   <= 32'h0;
                cycle_running <= 1'b1;
            end else begin
                // Cycle counter: runs until done or error
                if (cycle_running) begin
                    cycle_count <= cycle_count + 32'h1;
                    if (ssm_done || ssm_error)
                        cycle_running <= 1'b0;
                end
                // Sequence counter: one tick per output token consumed.
                // ssm_y_rd_en is a registered output of the read FSM, so
                // it is stable and glitch-free when sampled here.
                if (ssm_y_rd_en)
                    seq_count <= seq_count + 32'h1;
            end
        end
    end

    // ================================================================
    // AXI Read Channel — 4-state FSM
    //
    //   R_IDLE    : waiting for ARVALID
    //   R_Y_POP   : rd_en pulsed this cycle; FIFO registered output updates
    //               at the END of this cycle (not yet readable)
    //   R_Y_WAIT  : FIFO registered data_out now valid; capture it
    //   R_RESPOND : RVALID asserted, waiting for RREADY
    // ================================================================
    typedef enum logic [2:0] {
        R_IDLE    = 3'd0,
        R_Y_POP   = 3'd1,
        R_Y_WAIT  = 3'd2,
        R_RESPOND = 3'd3
    } rstate_t;

    rstate_t r_state;
    logic [6:0] ar_addr;

    always_ff @(posedge S_AXI_ACLK) begin
        if (!S_AXI_ARESETN) begin
            r_state       <= R_IDLE;
            S_AXI_ARREADY <= 1'b1;
            S_AXI_RVALID  <= 1'b0;
            S_AXI_RDATA   <= 32'h0;
            S_AXI_RRESP   <= 2'b00;
            ar_addr       <= '0;
            ssm_y_rd_en   <= 1'b0;
        end else begin
            ssm_y_rd_en <= 1'b0;    // default deassert every cycle

            case (r_state)

                // ----------------------------------------------------
                R_IDLE: begin
                    if (S_AXI_ARVALID && S_AXI_ARREADY) begin
                        ar_addr       <= safe_araddr;
                        S_AXI_ARREADY <= 1'b0;

                        if (safe_araddr[6:2] == 5'h03) begin // REG_Y_DATA (0x0C)
                            if (!ssm_y_fifo_empty) begin
                                // Pop the FIFO; data_out updates at END of this cycle.
                                // Must wait in R_Y_POP, then sample in R_Y_WAIT.
                                ssm_y_rd_en <= 1'b1;
                                r_state     <= R_Y_POP;
                            end else begin
                                S_AXI_RDATA  <= 32'h0;
                                S_AXI_RVALID <= 1'b1;
                                r_state      <= R_RESPOND;
                            end
                        end else if (safe_araddr[6]) begin // 0x40 - 0x7F: hidden state read
                            // ar_addr[5:2] is the element index
                            r_state      <= R_Y_WAIT; // reuse Y_WAIT for 1-cycle latency
                        end else begin
                            S_AXI_RDATA  <= rd_data_mux(safe_araddr[4:0]);
                            S_AXI_RVALID <= 1'b1;
                            r_state      <= R_RESPOND;
                        end
                    end
                end

                // ----------------------------------------------------
                // rd_en was high last cycle; FIFO is latching the pop
                // at the END of this cycle — data_out not valid yet.
                R_Y_POP: begin
                    r_state <= R_Y_WAIT;
                end

                // ----------------------------------------------------
                // FIFO registered data_out is now valid; capture it.
                R_Y_WAIT: begin
                    if (ar_addr[6])
                        S_AXI_RDATA <= {16'h0000, ssm_axi_h_rd_data};
                    else
                        S_AXI_RDATA <= {16'h0000, ssm_y_out};

                    S_AXI_RVALID <= 1'b1;
                    r_state      <= R_RESPOND;
                end

                // ----------------------------------------------------
                R_RESPOND: begin
                    if (S_AXI_RVALID && S_AXI_RREADY) begin
                        S_AXI_RVALID  <= 1'b0;
                        S_AXI_ARREADY <= 1'b1;
                        r_state       <= R_IDLE;
                    end
                end

                default: r_state <= R_IDLE;
            endcase
        end
    end

    // ================================================================
    // Read data mux (combinational; called in R_IDLE at address-accept time)
    // ================================================================
    function automatic logic [31:0] rd_data_mux(logic [4:0] addr);
        case (addr)
            REG_STATUS: return {27'h0,
                                ssm_y_fifo_empty,   // bit 4
                                ssm_x_fifo_full,    // bit 3
                                error_latch,        // bit 2
                                done_latch,         // bit 1
                                ssm_busy};          // bit 0
            REG_SEQ_COUNT:   return seq_count;
            REG_CYCLE_COUNT: return cycle_count;
            // Write-only and reserved registers return 0
            default:         return 32'h0;
        endcase
    endfunction

    // ================================================================
    // ssm_top instantiation
    // ================================================================
    ssm_top u_ssm_top (
        .clk          (S_AXI_ACLK),
        .rst_n        (ssm_rst_n),
        .seq_start    (ssm_seq_start),
        .token_valid  (ssm_token_valid),
        .busy         (ssm_busy),
        .done         (ssm_done),
        .error        (ssm_error),
        .x_in         (ssm_x_in),
        .x_wr_en      (ssm_x_wr_en),
        .x_fifo_full  (ssm_x_fifo_full),
        .y_out        (ssm_y_out),
        .y_rd_en      (ssm_y_rd_en),
        .y_fifo_empty (ssm_y_fifo_empty),
        .param_wr_en  (ssm_param_wr_en),
        .param_addr   (ssm_param_addr),
        .param_sel    (ssm_param_sel),
        .param_data   (ssm_param_data),
        .axi_h_addr   (ssm_axi_h_addr),
        .axi_h_rd_en  (ssm_axi_h_rd_en),
        .axi_h_rd_data(ssm_axi_h_rd_data)
    );

endmodule
