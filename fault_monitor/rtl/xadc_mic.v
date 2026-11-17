// xadc_mic.v - free-running XADC, single channel = VAUX15 (header P4 pins 9/10).
//
//   DCLK    = 100 MHz, ADCCLK = DCLK/4 = 25 MHz  ->  one conversion per 26 ADCCLK
//             = 961.5 kSPS (the XADC maximum).
//   Unipolar mode: 0 V .. 1 V -> code 0 .. 4095.  VAUXN is the return, tie it to GND.
//   Every end-of-conversion (EOC) we read DRP register 0x1F (= VAUX15 result) and
//   emit it as sample/sample_valid.  The result is left-justified in the 16-bit DO
//   word, so the 12-bit code is DO[15:4].
`timescale 1ns / 1ps

module xadc_mic (
    input  wire        clk,               // 100 MHz = DCLK
    input  wire        rst,
    input  wire        vauxp15,
    input  wire        vauxn15,
    output reg  [11:0] sample,
    output reg         sample_valid
);
    wire        eoc;
    wire        drdy;
    wire [15:0] do_bus;
    wire [4:0]  channel;
    wire        busy;
    wire [7:0]  alm;
    wire        ot, eos, jtagbusy, jtaglocked, jtagmodified;

    XADC #(
        // CONFIG0: AVG=none, unipolar, continuous (not event driven), default
        //          acquisition, CH = 0x1F (VAUX15)
        .INIT_40(16'h001F),
        // CONFIG1: SEQ = 0011 (single channel), all alarms/OT disabled
        .INIT_41(16'h3F0F),
        // CONFIG2: ADCCLK divider = 4, no power-down
        .INIT_42(16'h0400),
        // sequencer registers: unused in single-channel mode
        .INIT_48(16'h0000), .INIT_49(16'h0000),
        .INIT_4A(16'h0000), .INIT_4B(16'h0000),
        .INIT_4C(16'h0000), .INIT_4D(16'h0000),
        .INIT_4E(16'h0000), .INIT_4F(16'h0000),
        // alarm thresholds: unused (alarms are disabled above)
        .INIT_50(16'h0000), .INIT_51(16'h0000), .INIT_52(16'h0000), .INIT_53(16'h0000),
        .INIT_54(16'h0000), .INIT_55(16'h0000), .INIT_56(16'h0000), .INIT_57(16'h0000),
        .INIT_58(16'h0000), .INIT_59(16'h0000), .INIT_5A(16'h0000), .INIT_5B(16'h0000),
        .INIT_5C(16'h0000), .INIT_5D(16'h0000), .INIT_5E(16'h0000), .INIT_5F(16'h0000),
        .SIM_MONITOR_FILE("xadc_sim_input.txt")
    ) xadc_i (
        .DCLK         (clk),
        .RESET        (rst),
        .CONVST       (1'b0),
        .CONVSTCLK    (1'b0),
        .VP           (1'b0),
        .VN           (1'b0),
        .VAUXP        ({vauxp15, 15'b0}),
        .VAUXN        ({vauxn15, 15'b0}),
        .DADDR        (7'h1F),             // VAUX15 result register
        .DEN          (eoc),               // read the result at every end of conversion
        .DWE          (1'b0),
        .DI           (16'h0000),
        .DO           (do_bus),
        .DRDY         (drdy),
        .EOC          (eoc),
        .EOS          (eos),
        .BUSY         (busy),
        .CHANNEL      (channel),
        .ALM          (alm),
        .OT           (ot),
        .JTAGBUSY     (jtagbusy),
        .JTAGLOCKED   (jtaglocked),
        .JTAGMODIFIED (jtagmodified),
        .MUXADDR      ()
    );

    always @(posedge clk) begin
        sample_valid <= drdy;
        if (drdy) sample <= do_bus[15:4];
    end
endmodule
