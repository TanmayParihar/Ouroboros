// recurrence_unit.sv
// Computes h_new[i] = A_bar[i] * h_old[i] + B_bar[i] * x_t
// for all i = 0..N-1 sequentially.
//
// Each element reads A[i], B[i], and h[i], discretizes A/B for the current
// token, then writes the updated hidden state back to BRAM.

`timescale 1ns/1ps
import fixed_point_pkg::*;

module recurrence_unit (
    input  logic               clk,
    input  logic               rst_n,
    input  logic               start,
    input  logic signed [15:0] x_t,

    // Parameter BRAM read interface
    output logic [3:0]         param_addr,
    output logic               param_rd_en,
    input  logic signed [15:0] a_param,
    input  logic signed [15:0] b_param,

    // Hidden state BRAM port A interface
    output logic [3:0]         h_addr,
    output logic               h_rd_en,
    input  logic signed [15:0] h_rd_data,
    output logic signed [15:0] h_wr_data,
    output logic               h_wr_en,

    output logic               done
);

    typedef enum logic [2:0] {
        IDLE,
        READ,
        WAIT_READ,
        START_DISC,
        WAIT_DISC,
        CALC_PRODUCTS,
        ADD_SAT,
        WRITE_STATE
    } state_t;

    state_t state;
    logic [3:0] elem_idx;

    logic signed [15:0] h_old;
    logic signed [15:0] a_param_reg;
    logic signed [15:0] b_param_reg;
    logic signed [15:0] a_bar_reg;
    logic signed [15:0] b_bar_reg;
    logic signed [31:0] ah_wide_reg;
    logic signed [31:0] bx_wide_reg;
    logic signed [32:0] sum_wide;
    logic signed [15:0] h_new;

    logic               disc_start;
    logic signed [15:0] disc_a_bar;
    logic signed [15:0] disc_b_bar;
    logic               disc_done;

    // Fixed delta for discretization (e.g., 1.0 in Q4.12 format)
    localparam signed [15:0] constant_delta = 16'h1000;

    discretize_unit u_disc (
        .clk       (clk),
        .rst_n     (rst_n),
        .start     (disc_start),
        .delta_raw (x_t),  // Use current token x_t for dynamic delta computation
        .A_param   (a_param_reg),
        .B_param   (b_param_reg),
        .A_bar     (disc_a_bar),
        .B_bar     (disc_b_bar),
        .done      (disc_done)
    );

    assign sum_wide = {ah_wide_reg[31], ah_wide_reg} + {bx_wide_reg[31], bx_wide_reg};

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            state        <= IDLE;
            elem_idx     <= '0;
            param_addr   <= '0;
            param_rd_en  <= 1'b0;
            h_addr       <= '0;
            h_rd_en      <= 1'b0;
            h_wr_data    <= '0;
            h_wr_en      <= 1'b0;
            done         <= 1'b0;
            h_old        <= '0;
            a_param_reg  <= '0;
            b_param_reg  <= '0;
            a_bar_reg    <= '0;
            b_bar_reg    <= '0;
            ah_wide_reg  <= '0;
            bx_wide_reg  <= '0;
            h_new        <= '0;
            disc_start   <= 1'b0;
        end else begin
            param_rd_en <= 1'b0;
            h_rd_en     <= 1'b0;
            h_wr_en     <= 1'b0;
            done        <= 1'b0;
            disc_start  <= 1'b0;

            case (state)
                IDLE: begin
                    if (start) begin
                        elem_idx <= 4'd0;
                        state    <= READ;
                    end
                end

                READ: begin
                    param_addr  <= elem_idx;
                    param_rd_en <= 1'b1;
                    h_addr      <= elem_idx;
                    h_rd_en     <= 1'b1;
                    state       <= WAIT_READ;
                end

                WAIT_READ: begin
                    state <= START_DISC;
                end

                START_DISC: begin
                    h_old       <= h_rd_data;
                    a_param_reg <= a_param;
                    b_param_reg <= b_param;
                    disc_start  <= 1'b1;
                    state       <= WAIT_DISC;
                end

                WAIT_DISC: begin
                    if (disc_done) begin
                        $display("[RECUR] elem %0d: h_old=%h, x_t=%h", elem_idx, h_old, x_t);
                        a_bar_reg <= disc_a_bar;
                        b_bar_reg <= disc_b_bar;
                        state     <= CALC_PRODUCTS;
                    end
                end

                CALC_PRODUCTS: begin
                    ah_wide_reg <= $signed(a_bar_reg) * $signed(h_old);
                    bx_wide_reg <= $signed(b_bar_reg) * $signed(x_t);
                    state       <= ADD_SAT;
                end

                ADD_SAT: begin
                    if (sum_wide[32:27] == 6'b000000 || sum_wide[32:27] == 6'b111111) begin
                        h_new <= sum_wide[27:12];
                    end else if (sum_wide[32] == 1'b0) begin
                        h_new <= 16'h7FFF;
                    end else begin
                        h_new <= 16'h8000;
                    end
                    state <= WRITE_STATE;
                end

                WRITE_STATE: begin
                    h_addr    <= elem_idx;
                    h_wr_data <= h_new;
                    h_wr_en   <= 1'b1;
                    $display("[RECUR] elem %0d: h_new=%h", elem_idx, h_new);
                    if (elem_idx == 4'd15) begin
                        done  <= 1'b1;
                        state <= IDLE;
                    end else begin
                        elem_idx <= elem_idx + 1'b1;
                        state    <= READ;
                    end
                end

                default: state <= IDLE;
            endcase
        end
    end

endmodule
