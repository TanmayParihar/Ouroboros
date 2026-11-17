"""Constants shared by the PC code, the firmware table generator and the tests: the single source of truth
for the audio front end, the window and the classes.  Change a value here and regenerate
``firmware/src/fe_tables.h`` (``python scripts/gen_fe_tables.py``) - the tests fail if they drift apart."""

# ---- audio from the PL: 961538.46 SPS XADC / 64 (rtl: mic_stream.v), 14-bit, DC at 8192
FS = 15024
ADC_ZERO = 8192.0                 # code of 0 V AC
ADC_FULL = 8192.0                 # +-1.0 "full scale" = 8192 codes

# ---- front end: Hann(N_FFT) frames, hop HOP, 16 mel bands, log power in dB re full scale
N_FFT = 1024                      # 68 ms, 14.7 Hz bins
HOP = 512                         # 34.1 ms -> 29.3 frames/s
N_MELS = 16                       # = the accelerator firmware's patch_dim limit: one frame = one token
FMIN, FMAX = 80.0, 7000.0
DB_EPS = 1e-10

# ---- frame wire/storage format (u8): q = round((dB + 100) / 0.4), 0..250
Q_OFFSET_DB = 100.0
Q_STEP_DB = 0.4
Q_MAX = 250

# ---- decision window (one SPEC call = T tokens of N_MELS values)
T = 192                           # frames per window = 6.55 s
DECIDE_EVERY = 8                  # new decision every 8 frames = 0.27 s
SPAN_Q = 300                      # window normalisation: (q - mean(q)) maps +-SPAN_Q/2 q-units (+-60 dB) to [0, 1]

# ---- classes: 0 = no machine (anything else: speech, noise, silence...), then normal / fault per machine
MACHINES = ("fan", "pump", "slider", "valve")
LABELS = ["none"] + ["%s %s" % (m, s) for m in MACHINES for s in ("normal", "fault")]
NUM_CLASSES = len(LABELS)         # 9 (the firmware allows 16)


def frame_seconds() -> float:
    return HOP / FS


def window_seconds() -> float:
    return T * HOP / FS


def class_info(k: int):
    """-> (machine or None, is_fault)"""
    if k <= 0:
        return None, False
    return MACHINES[(k - 1) // 2], (k - 1) % 2 == 1
