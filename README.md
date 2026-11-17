<p align="center"><img src="docs/logo_banner.png" width="100%" alt="Ouroboros logo"/></p>

# Ouroboros - Vision Mamba MNIST Accelerator on Zynq-7020

A complete, from-scratch implementation of a **Vision Mamba SSM inference accelerator** on a Numato Styx FPGA board (Zynq-7020). The entire vertical stack - RTL design, formal verification, quantization-aware training, bare-metal firmware, and a Python host app - was built and debugged until hardware, simulator, and trained model agreed bit-for-bit.

**85% MNIST test accuracy - 2,200 parameters - 0.12 ms PL compute per image**

---

## What it does

A 28x28 MNIST image is divided into 2x2 patches (196 tokens). Each token passes through two stacked SSM (State Space Model) layers in the FPGA programmable logic. The ARM Cortex-A9 handles patch embedding, projections, gating, and the classification head in bare-metal C. Results stream over UART to a Python host app.

---

## Hardware

| Component | Detail |
|---|---|
| Board | Numato Styx (Zynq-7020, xc7z020clg484-1) |
| PL clock | 100 MHz |
| Fixed-point format | Q4.12 datapath, Q2.14 BRAM storage |
| SSM dimensions | d_state = d_inner = d_model = 16 |
| PL compute | ~12,160 cycles = 0.12 ms per image |
| End-to-end | ~48 ms per image (~20 img/s) |

---

## Repo layout

```
rtl/                  SystemVerilog sources (single source of truth)
  fixed_point_pkg.sv    Q-format helpers, saturation arithmetic
  bram_sdp/tdp.sv       BRAM wrappers
  sync_fifo.sv          Registered-output synchronous FIFO
  fp_mult_sat.sv        Q4.12 saturating multiplier
  format_conv.sv        Q2.14 -> Q4.12 (arithmetic right shift)
  exp_lut.sv/.hex       256-entry exp LUT for A-bar discretisation
  softplus_lut.sv/.hex  256-entry softplus LUT for delta
  discretize_unit.sv    delta, A_bar, B_bar computation
  recurrence_unit.sv    h = A_bar*h + B_bar*x  (the SSM step)
  output_unit.sv        y = C*h
  ssm_datapath.sv       Connects units with BRAMs
  ssm_control.sv        AXI-Lite FSM + burst sequencer
  ssm_top.sv            Top-level
  ssm_axi_wrapper.sv    AXI4-Lite slave wrapper
  *_tb.sv               Unit testbenches

constraints/
  numato_styx.xdc       Pin assignments for the Styx board

ip_repo/
  ssm_axi_wrapper_v1.0/ Vivado-packaged IP ready for IP Catalog

scripts/
  create_bd.tcl         One-shot: project -> BD -> bitstream -> .xsa

vivado_proj/
  rebuild.tcl           Re-run synthesis + impl on an existing project

formal/
  *.sv / *.sby          SymbiYosys formal proofs (run: sby -f <name>.sby)

model/
  model.py              Vision Mamba model (PyTorch)
  train.py              Float baseline training
  train_hw.py           Hardware-aware QAT (LUT-exact forward pass)
  train_hw_kaggle.ipynb Self-contained Kaggle notebook (float -> QAT)
  quantize_export.py    Export Q2.14 weights to .bin
  pinpoint_accuracy.py  Bit-exact Python RTL simulator
  pinpoint_ablation.py  Quantisation ablation study
  pinpoint_ranges.py    Dynamic-range analysis
  host_app.py           UART host app with benchmark mode
  requirements.txt

vitis_app/
  src/                  Bare-metal C firmware
    main.c, inference.c/h, ssm_driver.c/h
    uart_protocol.c/h, fixed_point.h
    embedded_model.h / embedded_model_data.c
  create_vitis_app.py   Scripted Vitis workspace creation
  generate_embedded_model.py  Weight .bin -> C arrays

deploy/
  jtag_program.bat      Double-click JTAG deploy (Windows)
  jtag_program.tcl      XSCT: connect -> rst -> fpga -> dow -> con
  weights/              Pre-trained Q2.14 .bin weight files

tools/
  gen_exp_lut.py        Regenerate exp LUT
  gen_softplus_lut.py   Regenerate softplus LUT
  gen_formal_lut_pkg.py Regenerate formal LUT package
```

---

## Reproducing from scratch

### Prerequisites

| Tool | Version |
|---|---|
| Vivado / Vitis | 2025.1 |
| Python | 3.10+ |
| PyTorch | 2.x (GPU optional) |
| SymbiYosys | any recent (formal proofs only) |
| Board | Numato Styx or any Zynq-7020 (adjust XDC) |

### 1. Train

```bash
cd model && pip install -r requirements.txt

# Local GPU - two stages
python train.py --epochs 30 --save checkpoints/float_best.pt
python train_hw.py --init-from checkpoints/float_best.pt --epochs 20

# Or upload train_hw_kaggle.ipynb to Kaggle (free GPU, both stages built-in)
```

Export weights (or skip and use the pre-built ones in `deploy/weights/`):

```bash
python quantize_export.py --checkpoint checkpoints_hw/best.pt --out ../deploy/weights/
python generate_embedded_model.py ../deploy/weights/ ../vitis_app/src/
```

### 2. Build bitstream

```tcl
vivado -mode batch -source scripts/create_bd.tcl
```

Outputs `vivado_proj/ouroboros.bit` and `vivado_proj/ouroboros.xsa`.

### 3. Build firmware

```bash
cd vitis_app && vitis -s create_vitis_app.py
# ELF: vitis_app/vitis_ws/ouroboros_app/build/ouroboros_app.elf
```

### 4. Deploy over JTAG

```
deploy\jtag_program.bat           # Windows - double-click
xsct deploy/jtag_program.tcl     # or from any shell
```

### 5. Run inference

```bash
cd model
python host_app.py --port COM8 --mnist-demo    # interactive demo
python host_app.py --port COM8 --bench 50      # latency benchmark
```

---

## Architecture

### Fixed-point format

**Q4.12**: 16-bit signed, range +-8, resolution 1/4096. Parameters stored as **Q2.14** in BRAM and converted at read-time via a 2-bit arithmetic right shift.

The +-8 range was set after `pinpoint_ranges.py` measured hidden-state magnitudes up to 249 in a naive float-mapped implementation - this overflow was the root cause of 5/10 FPGA accuracy before QAT.

### SSM equations (per token)

```
delta = softplus(x_t)                  [discretize_unit + softplus LUT]
A_bar = exp(A * delta)                 [discretize_unit + exp LUT]
B_bar = delta * B                      [discretize_unit]
h     = A_bar * h_prev + B_bar * x_t  [recurrence_unit]
y     = C * h                          [output_unit]
```

`exp` and `softplus` use 256-entry LUTs indexed by the 8 MSBs of the Q4.12 input. All multiplies are Q4.12 saturating (`fp_mult_sat.sv`).

### Burst-mode AXI driver

All 196 tokens are written to the input FIFO before START is asserted. The PL core drains the FIFO back-to-back with no per-token AXI handshaking, then the host drains the output FIFO. This saved ~4 ms vs. the original per-token write-pulse-poll-read loop.

### Quantization-aware training

`train_hw.py` parses LUT contents from the synthesized `.sv` files and uses them as float tensors during training with a straight-through estimator (STE). `fake_q412()` applies a **natural clamp gradient** (zero outside +-8) and STE only for rounding. This was critical: wrapping STE around the clamp caused the optimizer to reward saturation, degrading accuracy epoch-over-epoch.

---

## Debugging journal

### Bug 1 - FIFO read timing (2/10 -> 5/10 FPGA accuracy)

`sync_fifo` has a registered output: `data_out` is valid one cycle *after* `rd_en`. The original AXI read FSM went `R_IDLE -> R_Y_WAIT -> R_RESPOND`, asserting `rd_en` and capturing `rdata` in the same state transition - reading stale data on every token.

Fix: insert `R_Y_POP` between `R_Y_WAIT` and `R_RESPOND` to absorb the one-cycle pipeline latency.

### Bug 2 - Dynamic range overflow (5/10 -> 7/10 FPGA accuracy)

`pinpoint_ranges.py` measured hidden-state magnitudes up to 249 at layer 1, saturating the Q4.12 +-8 datapath on nearly every token.

Fix: hardware-aware QAT with LUT-exact training forward pass. After retraining, `pinpoint_accuracy.py` confirmed 100% agreement between the Python simulator and FPGA silicon.

### Remaining gap

At 2,200 parameters and 85% test accuracy, 1-2 misses out of 10 random images is statistically expected. The hardware is correct; this is a model capacity limit.

---

## Results

| Metric | Value |
|---|---|
| MNIST test accuracy (float) | 87% |
| MNIST test accuracy (QAT, hw-exact) | 85% |
| FPGA accuracy (10 random images) | 7/10 |
| PL compute | 0.12 ms (12,160 cycles @ 100 MHz) |
| End-to-end per image | ~48 ms |
| Parameters | ~2,200 |

---

## License

MIT

---

## Extension: machine fault monitor

The accelerator is also used on a long one-dimensional sequence task: a MAX9814 microphone feeds the PL through the XADC,
the ARM turns it into 16-band log-mel frames, and a 192-frame window is classified by the Mamba on the accelerator, next to a
CNN and a rule-based detector on the laptop (same frames). See [`fault_monitor/`](fault_monitor/README.md) for the setup photo,
results and how to run it.

<p align="center"><a href="fault_monitor/README.md"><img src="fault_monitor/setup_photo.jpg" width="40%" alt="Fault monitor setup"/></a></p>
