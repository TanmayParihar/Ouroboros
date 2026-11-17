# Adapting to a new microphone / speaker without recording machines

**Problem.** The same sound looks different behind a different microphone, loudspeaker and room (the laptop-speaker chain used for the demos:
about -11 dB at 192 Hz up to +6.5 dB at 6 kHz, plus the mic's noise floor). A model trained on clean datasets alone does badly there
(first live probe: 32 % of decisions right). Recording machines on site for hours is not an option.

**What we found (all numbers measured on the board's own frames, no new recordings for this note):**

| Idea | Result |
|---|---|
| Correct the live spectrum with the measured response (a per-band EQ; it also folds exactly into the model's first-layer bias, `faultmon/calibrate.py`) | helps a model that never saw the chain (real-val machine accuracy 5 % to 20 %), **hurts at another playback level** and hurts models already trained on the chain. The bands the speaker cannot reproduce (192 / 321 Hz) hold only noise; an EQ cannot undo noise. Not recommended. |
| Floor subtraction (power domain) | no effect at these levels (the signal is 20-25 dB above the floor) |
| **Put the chain into the training simulation** (profile = response + floor shape fitted from a short recording) | the working one. Models trained this way reach about 57-71 % on real-chain machine windows (CNN) |
| Fit that profile from **generic sounds only** (speech, ambient, other human sounds, other machines; no monitored machine) and use **no real windows** in training | CNN: 56.4 % average machine accuracy over three real-chain test sets, against 58.5 % for the model that also trained on recordings of the machines. Same response within 1.8 dB per band. |

So the only thing a new device needs is a **short generic calibration recording**, not machine recordings: `scripts/adapt_to_device.py`
fits the profile, simulates the training set through it (machine clips, voices and noises come from public datasets) and trains the models
(about an hour on a GPU, once per device type, not per site).

**What this means for a product.** In the field there is no loudspeaker; the microphone hears the machine directly, so the chain is only the
mic module, its mounting and the room. The mic module is the same hardware in every unit: calibrate it **once** (a reference speaker and a
quiet box, a few minutes), bake that profile into the training, and ship one model. The loudspeaker colouring of the laptop demo is a demo artefact.
A 10 s room-tone reading at installation can refine the floor shape.

**Mamba trained this way (`nm`, simulation only, no machine recordings, no real windows):** machine accuracy on the three real-chain test sets 45.0 / 40.0 / 71.9 % (real-val / demo at -18 / demo at -24 dBFS), average 52.3 %, against 34.8 / 47.4 / 67.4 %, average 49.9 %, for the Mamba that also trained on recordings (`fault_v2`). It is the app default; best at -24 dBFS, weaker than `fault_v2` at -18.

**Not validated yet:** a different microphone unit, real machines recorded directly
(the datasets are real machine recordings, but the test chain here is a speaker), pink noise or a sweep as the calibration signal (the generic spans used
here are speech and noises), fine-tuning an existing model instead of retraining from scratch.
