"""Export WAV files for the phone: clips the models never saw (the 'test' split), plus one scripted demo sequence.

    python scripts/make_demo_audio.py              # writes demo_audio/*.wav and demo_audio/CUE_SHEET.md

The machine clips are the test-split recordings of ONE machine id per type (normal and fault of the SAME machine, so the
only difference you hear is the fault); speech comes from LibriSpeech test speakers, other sounds from ESC-50 fold 5.
Every file is levelled to the same loudness so the phone volume is the same for all of them (the model removes the
overall gain anyway).  Sample rate is the PL's 15024 Hz, which every phone player resamples correctly.
"""
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from faultmon import FM_ROOT, spec as S                 # noqa: E402
from faultmon.data.bank import RealBank                 # noqa: E402

OUT = FM_ROOT / "demo_audio"
OUT.mkdir(exist_ok=True)
rng = np.random.default_rng(7)
bank = RealBank()
LEVEL_DB = -18.0


def level(x, db=LEVEL_DB):
    x = np.asarray(x, np.float32)
    g = 10 ** (db / 20) / (np.sqrt(np.mean(x ** 2)) + 1e-9)
    return np.clip(x * g, -0.98, 0.98)


def save(name, x):
    sf.write(OUT / name, level(x), S.FS, subtype="PCM_16")


def silence(sec):
    return (rng.standard_normal(int(sec * S.FS)) * 1e-4).astype(np.float32)


def machine_id(m):
    """one id that has test clips of both kinds"""
    ids = sorted({it["id"] for it in bank.mach[m].items})
    for i in ids:
        ok = all(sum(1 for it in bank.machine_items(m, f, "test") if it["id"] == i) >= 3 for f in (False, True))
        if ok:
            return i
    return ids[0]


def clips(m, fault, mid, n, split="test"):
    items = [it for it in bank.machine_items(m, fault, split) if it["id"] == mid]
    pick = rng.permutation(len(items))[:n]
    return [bank.mach[m].wave(items[i]) for i in pick]


def esc_clip(cats, split="test"):
    items = [it for it in bank.esc.items if it["cls"] in cats and it["split"] == split]
    return bank.esc.wave(items[int(rng.integers(len(items)))])


def speech(sec):
    items = bank.speech_items("test")
    out, n = [], 0
    while n < sec * S.FS:
        w = bank.sp.wave(items[int(rng.integers(len(items)))])
        out.append(w)
        out.append(silence(0.4))
        n += len(w)
    return np.concatenate(out)[: int(sec * S.FS)]


def mix(machine_wave, other, snr_db):
    other = other[: len(machine_wave)]
    other = other * (np.sqrt(np.mean(machine_wave ** 2)) / (np.sqrt(np.mean(other ** 2)) + 1e-9) * 10 ** (-snr_db / 20))
    return machine_wave[: len(other)] + other


cue = ["# Demo cue sheet", "",
       "Play each file from the phone speaker, 10-30 cm from the MAX9814, at a medium-loud volume. The dashboard needs about",
       "%.1f s of sound before the first decision and about 3 s to follow a change." % (S.window_seconds() / 2), ""]
ids = {m: machine_id(m) for m in S.MACHINES}
for m in S.MACHINES:
    for fault in (False, True):
        w = np.concatenate(clips(m, fault, ids[m], 2))
        save("%s_%s.wav" % (m, "fault" if fault else "normal"), w)
cue += ["## 1. One machine at a time (20 s each)", "",
        "| file | what you should see |", "|---|---|"]
for m in S.MACHINES:
    cue.append("| `%s_normal.wav` | %s NORMAL |" % (m, m.upper()))
    cue.append("| `%s_fault.wav` | %s FAULT |" % (m, m.upper()))

save("speech.wav", speech(20))
save("human_sounds.wav", np.concatenate([esc_clip({c}) for c in ("coughing", "laughing", "clapping", "footsteps", "sneezing")]))
save("ambient.wav", np.concatenate([esc_clip({c}) for c in ("rain", "wind", "chirping_birds", "door_wood_knock")]))
save("other_machines.wav", np.concatenate([esc_clip({c}) for c in ("vacuum_cleaner", "engine", "washing_machine", "hand_saw")]))
cue += ["", "## 2. Sounds that must NOT switch anything on (stay at NO MACHINE)", "",
        "| file | content |", "|---|---|",
        "| `speech.wav` | LibriSpeech test speakers talking |",
        "| `human_sounds.wav` | cough, laugh, clap, footsteps, sneeze |",
        "| `ambient.wav` | rain, wind, birds, door knock |",
        "| `other_machines.wav` | vacuum cleaner, engine, washing machine, hand saw (machines, but not the monitored ones) |"]

fan_n = np.concatenate(clips("fan", False, ids["fan"], 2))
valve_f = np.concatenate(clips("valve", True, ids["valve"], 2))
save("fan_normal_plus_speech.wav", mix(fan_n, speech(20), 10))
save("valve_fault_plus_speech.wav", mix(valve_f, speech(20), 10))
cue += ["", "## 3. A machine with people talking over it (speech 10 dB below the machine)", "",
        "| file | what you should see |", "|---|---|",
        "| `fan_normal_plus_speech.wav` | FAN NORMAL (voices must not hide it or cause a fault) |",
        "| `valve_fault_plus_speech.wav` | VALVE FAULT |",
        "",
        "Live version: play `fan_normal.wav` and talk next to the mic yourself.", ""]

# ---- one scripted run, about 2.5 minutes
seq, t, rows = [], 0.0, []


def add(label, w, expect):
    global t
    seq.append(w)
    rows.append((t, t + len(w) / S.FS, label, expect))
    t += len(w) / S.FS


add("silence", silence(6), "NO MACHINE")
add("fan, normal", np.concatenate(clips("fan", False, ids["fan"], 2))[: 15 * S.FS], "FAN NORMAL")
add("people talking", speech(10), "NO MACHINE")
add("fan, fault", np.concatenate(clips("fan", True, ids["fan"], 2))[: 15 * S.FS], "FAN FAULT")
add("vacuum cleaner (another machine)", np.concatenate([esc_clip({"vacuum_cleaner"}), esc_clip({"engine"})])[: 10 * S.FS], "NO MACHINE")
add("valve, normal", np.concatenate(clips("valve", False, ids["valve"], 2))[: 15 * S.FS], "VALVE NORMAL")
add("valve, fault", np.concatenate(clips("valve", True, ids["valve"], 2))[: 15 * S.FS], "VALVE FAULT")
add("pump, normal", np.concatenate(clips("pump", False, ids["pump"], 2))[: 15 * S.FS], "PUMP NORMAL")
add("pump, fault", np.concatenate(clips("pump", True, ids["pump"], 2))[: 15 * S.FS], "PUMP FAULT")
save("demo_sequence.wav", np.concatenate(seq))
cue += ["## 4. `demo_sequence.wav` - the whole story in one file (%.0f s)" % t, "",
        "| from | to | playing | expected (after ~3 s) |", "|---|---|---|---|"]
for a, b, lab, ex in rows:
    cue.append("| %3.0f s | %3.0f s | %s | %s |" % (a, b, lab, ex))
cue += ["", "## Tips", "",
        "* Use the phone's loudspeaker (not earbuds), do-not-disturb on, volume medium-loud; keep the mic 10-30 cm away.",
        "* Run `scripts/board_check.py` or watch the level bar first: the level must not sit at the top (clipping) - if it does, move the phone back.",
        "* Machine ids used: " + ", ".join("%s id_%s" % (m, i) for m, i in ids.items()) + ". These are test-split recordings: never seen in training.",
        "* If the live result is clearly worse than `results/compare_fault.md`, that gap is the phone-speaker/room/mic effect: save the session in the app and tell me.",
        ]
(OUT / "CUE_SHEET.md").write_text("\n".join(cue) + "\n", encoding="utf-8")
print("wrote %d files to %s" % (len(list(OUT.glob("*.wav"))), OUT))
