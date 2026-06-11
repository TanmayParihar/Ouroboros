// discretize_unit.sv
// Computes SSM discretization per token:
//   delta   = softplus(delta_raw)          [via LUT, always positive]
//   A_bar   = exp(A_param * delta)         [via exp LUT]
//   B_bar   = delta * B_param              [via fp_mult_sat]
//
// Latency: ~9 clock cycles from start to done.
// Submodules: softplus_lut, exp_lut, fp_mult_sat (time-shared)

`timescale 1ns/1ps
import fixed_point_pkg::*;

module discretize_unit (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        start,
    input  logic signed [15:0] delta_raw,  // Q4.12
    input  logic signed [15:0] A_param,    // Q4.12 (pre-converted from Q2.14)
    input  logic signed [15:0] B_param,    // Q4.12
    output logic signed [15:0] A_bar,      // Q4.12
    output logic signed [15:0] B_bar,      // Q4.12
    output logic               done
);

    // -----------------------------------------------------------------------
    // FSM states
    // -----------------------------------------------------------------------
    typedef enum logic [3:0] {
        IDLE,
        SP_ADDR,       // compute softplus address, present to LUT
        SP_WAIT,       // wait 1 cycle for LUT read latency
        SP_DONE,       // capture delta
        EXP_MULT,      // launch A*delta multiply (fp_mult_sat)
        EXP_WAIT_MULT, // wait 1 cycle for multiplier
        EXP_ADDR,      // present exp address, wait for LUT
        EXP_DONE,      // capture A_bar; launch B*delta multiply
        BBAR_WAIT,     // wait 1 cycle for B_bar multiply
        FINISH
    } state_t;

    state_t state;

    // Internal registers
    logic signed [15:0] delta_reg;         // captured softplus output
    logic signed [15:0] a_delta_reg;       // captured A*delta product (negative Q4.12)
    logic [7:0]         sp_addr_reg;
    logic [7:0]         exp_addr_reg;

    // BUG FIX: 9-bit intermediate for exp LUT address to catch 256-overflow
    logic [8:0]         exp_addr_tmp;

    // Submodule wires
    logic [7:0]  sp_addr;
    logic [15:0] sp_out;

    logic [7:0]  exp_addr;
    logic [15:0] exp_out;

    logic        mult_valid_in;
    logic signed [15:0] mult_a, mult_b;
    logic signed [15:0] mult_result;
    logic        mult_valid_out;
    logic        mult_ovf;

    // -----------------------------------------------------------------------
    // Submodule instantiations
    // -----------------------------------------------------------------------
    softplus_lut u_softplus (
        .clk      (clk),
        .addr     (sp_addr),
        .data_out (sp_out)
    );

    exp_lut u_exp (
        .clk      (clk),
        .addr     (exp_addr),
        .data_out (exp_out)
    );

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
    // Address computation (combinational)
    // -----------------------------------------------------------------------
    // Softplus address: (delta_raw + 32768) >> 8  -> unsigned 8-bit
    assign sp_addr  = sp_addr_reg;
    assign exp_addr = exp_addr_reg;

    // BUG FIX: exp LUT address computation.
    // Use XOR 0x8000 to map signed range [-8, 0] to unsigned.
    // Values < -8 (0x8000) map to index 0.
    // Value = 0 (0x0000) maps to index 256 (clamped to 255).
    // Values > 0 map to index > 256 (clamped to 255).
    always_comb begin
        exp_addr_tmp = (mult_result ^ 16'h8000) >> 7;
    end

    // -----------------------------------------------------------------------
    // FSM
    // -----------------------------------------------------------------------
    always_ff @(posedge clk) begin
        if (!rst_n) begin
            state        <= IDLE;
            A_bar        <= '0;
            B_bar        <= '0;
            done         <= 1'b0;
            delta_reg    <= '0;
            a_delta_reg  <= '0;
            sp_addr_reg  <= '0;
            exp_addr_reg <= '0;
            mult_valid_in <= 1'b0;
            mult_a       <= '0;
            mult_b       <= '0;
        end else begin
            done          <= 1'b0;
            mult_valid_in <= 1'b0;

            case (state)
                IDLE: begin
                    if (start) begin
                        // Compute softplus LUT address using XOR 0x8000 to map
                        // signed range [-8, 8] to unsigned [0, 65535].
                        sp_addr_reg <= (delta_raw ^ 16'h8000) >> 8;
                        state       <= SP_ADDR;
                    end
                end

                SP_ADDR: begin
                    // Address registered to LUT this cycle; wait 1 cycle for output
                    state <= SP_WAIT;
                end

                SP_WAIT: begin
                    // Capture LUT output next cycle
                    state <= SP_DONE;
                end

                SP_DONE: begin
                    delta_reg <= $signed(sp_out);
                    // Launch A * delta
                    mult_a        <= A_param;
                    mult_b        <= $signed(sp_out);
                    mult_valid_in <= 1'b1;
                    state         <= EXP_MULT;
                end

                EXP_MULT: begin
                    // Wait for multiplier result
                    state <= EXP_WAIT_MULT;
                end

                EXP_WAIT_MULT: begin
                    // mult_result now has A*delta (should be negative since A<0, delta>0)
                    a_delta_reg  <= mult_result;
                    // Compute exp LUT address with clamp fix
                    exp_addr_reg <= (exp_addr_tmp >= 9'd256) ? 8'd255 : exp_addr_tmp[7:0];
                    state        <= EXP_ADDR;
                end

                EXP_ADDR: begin
                    // Address driven to exp_lut; wait for latency
                    state <= EXP_DONE;
                end

                EXP_DONE: begin
                    A_bar <= $signed(exp_out);
                    // Launch delta * B
                    mult_a        <= delta_reg;
                    mult_b        <= B_param;
                    mult_valid_in <= 1'b1;
                    state         <= BBAR_WAIT;
                end

                BBAR_WAIT: begin
                    state <= FINISH;
                end

                FINISH: begin
                    B_bar <= mult_result;
                    done  <= 1'b1;
                    state <= IDLE;
                end

                default: state <= IDLE;
            endcase
        end
    end

endmodule
