// output_unit.sv
// Computes y_t = sum_{i=0}^{N-1} C[i] * h[i]  (dot product)
// Uses a 40-bit accumulator to prevent overflow, saturates to Q4.12 at end.
// Reads h from bram_tdp port B, C from bram_sdp port B.
// Latency: ~4 cycles per element + overhead = ~68 cycles total

`timescale 1ns/1ps
import fixed_point_pkg::*;

module output_unit (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        start,

    // Hidden state BRAM (port B)
    output logic [3:0]         h_addr,
    output logic               h_rd_en,
    input  logic signed [15:0] h_data,

    // C parameter BRAM (port B)
    output logic [3:0]         c_addr,
    output logic               c_rd_en,
    input  logic signed [15:0] c_data,

    output logic signed [15:0] y_out,
    output logic               y_valid,
    output logic               done
);

    // -----------------------------------------------------------------------
    // FSM
    // -----------------------------------------------------------------------
    typedef enum logic [2:0] {
        IDLE,
        READ,
        WAIT_READ,
        MULTIPLY,
        WAIT_MULT,
        ACCUMULATE,
        SATURATE
    } state_t;

    state_t      state;
    logic [3:0]  elem_idx;
    logic signed [39:0] accumulator;  // 40-bit Q8.24 extended

    // Multiplier (fp_mult_sat gives Q4.12; we also compute full product inline)
    logic        mult_valid_in;
    logic signed [15:0] mult_a, mult_b;
    logic signed [15:0] mult_result;
    logic        mult_valid_out;
    logic        mult_ovf;

    // Full 32-bit product for accumulation
    logic signed [31:0] prod_wide;

    // Captured BRAM reads
    logic signed [15:0] h_cap, c_cap;

    fp_mult_sat u_mult (
        .clk       (clk),
        .rst_n     (rst_n),
        .valid_in  (mult_valid_in),
        .a         (mult_a),
        .b         (mult_b),
        .result    (mult_result),
        .valid_out (mult_valid_out),
        .overflow  (mult_ovf)
    );

    // -----------------------------------------------------------------------
    // FSM logic
    // -----------------------------------------------------------------------
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            state         <= IDLE;
            elem_idx      <= '0;
            accumulator   <= '0;
            h_addr        <= '0;
            h_rd_en       <= 1'b0;
            c_addr        <= '0;
            c_rd_en       <= 1'b0;
            mult_valid_in <= 1'b0;
            mult_a        <= '0;
            mult_b        <= '0;
            y_out         <= '0;
            y_valid       <= 1'b0;
            done          <= 1'b0;
            h_cap         <= '0;
            c_cap         <= '0;
            prod_wide     <= '0;
        end else begin
            h_rd_en       <= 1'b0;
            c_rd_en       <= 1'b0;
            mult_valid_in <= 1'b0;
            y_valid       <= 1'b0;
            done          <= 1'b0;

            case (state)
                IDLE: begin
                    if (start) begin
                        elem_idx    <= 4'd0;
                        accumulator <= '0;
                        state       <= READ;
                    end
                end

                READ: begin
                    h_addr  <= elem_idx;
                    c_addr  <= elem_idx;
                    h_rd_en <= 1'b1;
                    c_rd_en <= 1'b1;
                    state   <= WAIT_READ;
                end

                WAIT_READ: begin
                    // BRAM output valid next cycle
                    state <= MULTIPLY;
                end

                MULTIPLY: begin
                    h_cap         <= h_data;
                    c_cap         <= c_data;
                    // Compute full-precision product (won't use fp_mult_sat saturated result)
                    prod_wide     <= $signed(c_data) * $signed(h_data);
                    mult_a        <= c_data;
                    mult_b        <= h_data;
                    mult_valid_in <= 1'b1;
                    state         <= WAIT_MULT;
                end

                WAIT_MULT: begin
                    // prod_wide is ready (registered in MULTIPLY)
                    state <= ACCUMULATE;
                end

                ACCUMULATE: begin
                    // Add Q8.24 product into 40-bit accumulator
                    accumulator <= accumulator + {{8{prod_wide[31]}}, prod_wide};
                    if (elem_idx == 4'd15) begin
                        state <= SATURATE;
                    end else begin
                        elem_idx <= elem_idx + 1'b1;
                        state    <= READ;
                    end
                end

                SATURATE: begin
                    // Saturate 40-bit Q8.24 accumulator to Q4.12
                    // Guard: bits[39:27] must all equal for no overflow
                    if (accumulator[39:27] == 13'h0000 || accumulator[39:27] == 13'h1FFF) begin
                        y_out <= accumulator[27:12];
                    end else if (accumulator[39] == 1'b0) begin
                        y_out <= 16'h7FFF;
                    end else begin
                        y_out <= 16'h8000;
                    end
                    y_valid <= 1'b1;
                    done    <= 1'b1;
                    state   <= IDLE;
                end

                default: state <= IDLE;
            endcase
        end
    end

endmodule
