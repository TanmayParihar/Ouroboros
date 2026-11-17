# Machine fault monitor: rule-based vs CNN vs Mamba on the Styx FPGA

<p align="center"><img src="setup_photo.jpg" width="60%" alt="Machine fault monitor running live: laptop dashboard, Styx board, MAX9814 microphone on a breadboard"/></p>
<p align="center"><i>Live setup: the dashboard (top) shows the microphone spectrogram and three verdicts; the Styx board with the Ouroboros accelerator and the MAX9814 module (bottom) computes the Mamba verdict.</i></p>

A live demo and a fair comparison, built as an extension of the Ouroboros accelerator to a long one-dimensional sequence
task. A MAX9814 microphone listens to machine sounds played through a loudspeaker. Three detectors watch **the same
16-band log-mel frames** and answer *"is a machine running, which, and is it faulty?"*:

| Detector | Runs on | What it is |
|---|---|---|
| **Rule-based** | laptop, numpy | spectral template + variability thresholds + a speech-rhythm gate, all calibrated on *normal* recordings only |
| **CNN** | laptop, PyTorch (CPU) | small 2-D CNN, parameter-matched to the Mamba (a 4x larger one is trained as a reference) |
| **SSM (Mamba)** | **Styx FPGA** (the Ouroboros accelerator, all 16 hidden states) | the MineBoros N=16 Mamba, QAT-trained, bit-exact with the RTL |

Only machine sounds should switch a detector on. Speech, other human sounds, ambient noise, *other* machines (vacuum
cleaner, engine, ...) and silence must leave it at **NO MACHINE**; a machine with people talking over it must still be
recognised. Training and the test grid are built around exactly that.

```
phone speaker ─► MAX9814 ─► XADC (PL, 961 kSPS) ─► /64 decimator ─► FIFO ─► AXI ─► ARM: 1024-pt FFT, 16 mel bands, dB, u8
                                                                                 │  F:<frame> lines (29 per second)
                                                                                 ▼
                                            window of 192 frames (6.5 s) ─► SPEC ─► Mamba on the accelerator ─► D:<decision>
                                                         │                                  │
UART ◄────────────────────────────────────────────────────┴──────────────────────────────────┘
 │
 ▼ laptop: dashboard (fmapp) — the SAME frames feed the rule-based detector and the CNN; the SSM answer is the board's own
```

## Status and results (measured)

* **Board verified.** The merged bitstream (accelerator + microphone block) and the streaming firmware run on the Styx
  board. The Mamba verdict computed on the board matched the bit-exact software replica in 25 of 25 checks (probabilities
  within 0.0005); one decision takes about 33 ms with the 2-layer model (a 3-layer model was tried: no gain, 49 ms).
* **Default model `nm`** is trained on simulation only, with the loudspeaker + room + microphone response fitted from a short
  recording of generic non-machine sounds (`scripts/fit_channel.py`, `CALIBRATION.md`). No machine was recorded for training.
* **Accuracy is a tie, not a win.** Exact-class accuracy on simulated windows (machine alone): Mamba 71.7 %, CNN 73.3 %,
  rule-based 14 %. Live, demo files played through a laptop speaker: Mamba 71 %, CNN 76 %, rule-based 27 %. The case for the
  Mamba is structural (small fixed state, one regular engine, formally verifiable datapath), see the project report.
* **Input level matters.** The microphone saturates when the speaker is too loud (above about -25 dB on the dashboard's mic
  readout); the dashboard shows "too loud / too quiet / good".
* **Replay without audio.** The dashboard can replay a saved session (`.npz` of recorded frames) with no sound:
  `python scripts/ui_replay_shot.py --session results/probe_nm3.npz` renders a screenshot offscreen.

## Dependencies (not in this repository)

The package reuses the `ouroboros_v2` (bundle format, bit-exact RTL replica, UART transport) and `MineBoros` packages and
the PL/PS firmware sources derived from them (`faultmon/__init__.py` puts them on `sys.path`). Large data (`data/`, 12 GB),
trained checkpoints and demo audio are not included; `scripts/download_data.py` and `train_fault_monitor.bat` recreate them.

## What is in the folder

| Path | |
|---|---|
| `train_fault_monitor.bat` | **download → cache → windows → train all three → `results/compare_fault.md`** (resumable) |
| `run_app.bat` | the live dashboard (`python -m fmapp`) |
| `rtl/add_mic_to_bd.bat` | merges the microphone block into the Ouroboros bitstream (about 10 min) |
| `deploy_board.bat` | firmware build + JTAG program + `scripts/board_check.py` |
| `faultmon/` | the package: `spec.py` (all constants), `frontend.py`, `channel.py`, `data/`, `detectors/`, `engine.py`, `sources/`, `protocol.py`, `train.py`, `evaluate.py` |
| `fmapp/` | PySide6 dashboard |
| `scripts/` | `download_data`, `build_cache`, `make_dataset`, `train_all`, `board_check`, `gen_fe_tables`, `ui_smoke` |
| `firmware/` | `patch_firmware.py` (derives `src/` from MineBoros/v2), `overlay/` (front end in C, mic driver, streaming loop), `build_firmware.py` |
| `rtl/` | `mic_axi_core.v`, `mic_axi.v`, `xadc_mic.v`, `mic_pins.xdc`, `tb/tb_mic_axi.sv`, `run_sim.bat`, `add_mic_to_bd.tcl` |
| `tests/` | `test_core.py` (front end, channel, mixer, protocol, engine, fake board), `test_fe_c.py` (ARM C code vs numpy) |

## Quick start

```bat
train_fault_monitor.bat            :: 45-60 min on an RTX 4070; --quick for a 5-minute pipeline test
run_app.bat                        :: pick "Demo: built-in clip on the PC" or "WAV file(s)" (+ "simulate phone speaker")
```
With the board: wire the mic as in `../mic_test/README.md`, then

```bat
rtl\add_mic_to_bd.bat              :: once: merged bitstream (needs the Vivado GUI closed)
deploy_board.bat                   :: build + program + check;  then run_app.bat -> source "Styx board"
```

## The three design decisions that matter

1. **One front end for everything** (`faultmon/frontend.py`; `firmware/overlay/fe.c` is the same arithmetic in C). 1024-sample
   Hann frames, hop 512 (29.3 frames/s at the PL's 15.024 kHz), 16 mel bands 80 Hz–7 kHz, dB re full scale, stored as u8
   (0.4 dB steps). A *window* of 192 frames is normalised by an integer-exact operation that removes the overall gain (phone
   volume, distance, the MAX9814's AGC) and keeps the spectral shape. The board sends the frames it computed to the PC, so
   the CNN and the rule-based detector see exactly what the accelerator sees, and the simulator can reproduce the board.
2. **Training data models the real chain.** Clean DCASE/MIMII machine clips, LibriSpeech speech and ESC-50 sounds are
   passed through `faultmon/channel.py`: phone-speaker response (no bass, resonances, saturation), room reverb, the mic's
   low-frequency noise floor and hum, and the MAX9814 AGC (fast attack, slow release, 0–40 dB). Voices that are *in the
   room* (not played by the phone) skip the speaker stage.
3. **Class 0 is a first-class class.** 9 outputs: `none`, then normal/fault for fan, pump, slider, valve. Training mixes:
   machine alone, machine + speech/human/ambient 3–25 dB down (label stays the machine), and for `none` speech, other
   human sounds, ambient, other machines, silence and combinations. ESC-50 and LibriSpeech are split by fold / speaker,
   machine clips by file hash (the same *machines* but never the same *recording* in train and test).

## Data (downloaded by `scripts/download_data.py`, 5.3 GB)

DCASE-2020 Task 2 development set (Zenodo 3678171, CC BY-NC-SA 4.0; MIMII recordings) for fan, pump, slider, valve,
LibriSpeech dev-clean (CC BY 4.0), ESC-50 (CC BY-NC 3.0). Cached at 15.024 kHz (`scripts/build_cache.py`):

| machine | clips | normal | fault | machine ids |
|---|---|---|---|---|
| fan | 5550 | 4075 | 1475 | 00 02 04 06 |
| pump | 4205 | 3749 | 456 | 00 02 04 06 |
| slider | 4094 | 3204 | 890 | 00 02 04 06 |
| valve | 4170 | 3691 | 479 | 00 02 04 06 |

## How the comparison is scored (`faultmon/evaluate.py`)

The same 15 x 120 test windows for every detector (`data/sets/test.npz`; test-split clips, test speakers, ESC fold 5):
*machine alone*, *machine + speech at 25/15/10/5/0 dB*, *+ other human sounds*, *+ ambient*, and the must-stay-quiet
conditions *speech, human, ambient, other machines, silence, speech + ambient, speech + human*. Reported: exact-class
accuracy per condition, false-activation rate on non-machine sounds, fault recall, false fault alarms, parameters and
ms per window on this PC. `python scripts/make_dataset.py --holdout-id 06 --prefix loid_` + `train_all.py --prefix loid_ --tag loid`
gives the harder leave-one-machine-out number (a machine the model has never heard).

## Honest limits (read before presenting)

* **The Mamba here is a window classifier, not a streaming one.** The accelerator clears its state at the start of each run
  and holds one channel's states at a time, so every decision re-runs the whole 6.5 s window (about 40 ms on the board with
  2 layers). The "constant memory per new sample" argument for state-space models does not apply to this hardware; what
  you can show is accuracy, robustness and the cost of an FPGA decision against the same task on a CPU.
* MineBoros found a size-matched CNN beating this Mamba on mineral spectra. Do not assume a different outcome here:
  `results/compare_fault.md` is the answer, whatever it says.
* The channel simulation is a model, not a measurement of *your* phone. Play held-out clips through your phone and
  save the session in the app; if the live accuracy is clearly below the table, record more through the real chain.
* The 16 mel bands are coarse for the harmonic structure of fans and pumps (a limit of the firmware's 16-value tokens).
* Only the 4 DCASE machine types and their recorded fault types are covered.

## Verification status (what was actually run)

| Piece | Checked |
|---|---|
| front end, channel, mixer, protocol, engine, fake board | `tests/test_core.py` |
| ARM C front end vs numpy | `tests/test_fe_c.py` (host gcc): frames equal to within 1 q-unit (>97 % exactly equal), window normalisation bit-identical |
| firmware streaming loop | `tests/test_audio_loop.py`: the real `audio_loop.c` + `fe.c` compiled on the host with the mic FIFO, UART and accelerator stubbed: frames equal the numpy front end (<= 1 q-unit), first decision after 96 frames then every 8, every `F:`/`D:`/`P:`/`M:` line parses, and the payload given to the accelerator is bit-identical to `frontend.window_u16` of the loop's own frames (also for the tiled warm-up windows) |
| mic RTL | `rtl/run_sim.bat` (xsim): 51 checks (ID, decimation vs a reference, FIFO order, empty flag, overrun + clear, ramp mode, alive flag) |
| merged Vivado design | `rtl/add_mic_to_bd.tcl` run on a **copy** of `vivado_proj`: validates, implements, writes bitstream + XSA. WNS **+2.88 ns** at 100 MHz, 1038 LUT / 1391 FF / 4 BRAM tiles (was 710 / 900 / 2), `mic_axi_0` at 0x43C10000, SSM still at 0x43C00000, `vauxp15`/`vauxn15` on H22/G22, UART pins T21/T22 unchanged, XSA lists the new peripheral |
| firmware | `vitis -s firmware/build_firmware.py` against that merged XSA: builds (ELF 767 KB), no warnings in the new files |
| dashboard | headless runs (PC source and fake-board source) on throw-away models: three detectors fed by the engine, screenshots reviewed |
| training | pipeline smoke-tested on synthetic data with 2-epoch schedules (accuracies there mean nothing); **the real run is yours** (`train_fault_monitor.bat`) |
| **on the board** | run on the Styx board over COM: firmware stream, XADC inside the merged design, loudspeaker loop; board decisions equal the bit-exact replica (25/25). `deploy_board.bat` ends with `scripts/board_check.py` |

Known environment quirks met while building this: Vivado on this PC sometimes fails to read one of its own data files
at random (`couldn't read file ... invalid argument`), so `add_mic_to_bd.bat` retries; the MSYS2 gcc here compiles
nothing (the host tests use the mingw gcc that ships with Vivado, `tps/mingw`); worker processes in `make_dataset.py` are
pinned to one thread each (without that the pool died from oversubscription).
