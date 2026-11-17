"""Derive fault_monitor/firmware/src from MineBoros/firmware/src (which is derived from ouroboros_v2/firmware/src).

    python firmware/patch_firmware.py

Idempotent: always starts from the MineBoros sources.  Adds (overlay/): fe.c/h + fe_tables.h (the audio front end),
mic_driver.c/h (the MAX9814 sample FIFO block of rtl/mic_axi_core.v), audio_loop.c/h (the MIC:1 streaming mode).
Changes: inference.[ch] (INF_PRINT: debug text can be muted while streaming), uart_protocol.[ch] (non-blocking
uart_try_read_line), main.c (MIC:1 command, banner).  The accelerator, the SPEC path and LOADW are untouched.
"""
from __future__ import annotations

import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
MINE_SRC = HERE.parents[2] / "MineBoros" / "firmware" / "src"
OVERLAY = HERE / "overlay"
OUT = HERE / "src"


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


def edit(s: str, pairs, name: str) -> str:
    for a, b in pairs:
        if a not in s:
            raise SystemExit("patch anchor not found in %s: %r" % (name, a[:80]))
        s = s.replace(a, b, 1)
    return s


def main() -> None:
    if not MINE_SRC.exists():
        raise SystemExit("MineBoros firmware sources not found: " + str(MINE_SRC) + " (run MineBoros/firmware/patch_firmware.py)")
    OUT.mkdir(exist_ok=True)
    keep = OUT / "embedded_model_data.c"
    keep_text = keep.read_text() if keep.exists() else None
    for f in list(MINE_SRC.glob("*.c")) + list(MINE_SRC.glob("*.h")):
        shutil.copy(f, OUT / f.name)
    if keep_text is not None:                      # the boot model belongs to this project (generate_embedded_model.py)
        keep.write_text(keep_text)
    for f in OVERLAY.iterdir():
        shutil.copy(f, OUT / f.name)
    files = {f.name: read(OUT / f.name) for f in OUT.iterdir() if f.suffix in (".c", ".h")}

    # ---- inference: a switch to mute the [INF] debug text while streaming
    files["inference.h"] = edit(files["inference.h"], [(
        "#endif // INFERENCE_H",
        """// Debug text from inside the inference (MIC streaming sets this to 1: the UART is the bottleneck).
extern int g_inf_quiet;
#define INF_PRINT(...) do { if (!g_inf_quiet) xil_printf(__VA_ARGS__); } while (0)

#endif // INFERENCE_H""")], "inference.h")
    s = files["inference.c"]
    n = s.count('xil_printf("[INF]')
    if n < 3:
        raise SystemExit("inference.c: expected several [INF] prints, found %d" % n)
    s = s.replace('xil_printf("[INF]', 'INF_PRINT("[INF]')
    s = edit(s, [('#include "xil_printf.h"', '#include "xil_printf.h"\nint g_inf_quiet = 0;')], "inference.c")
    files["inference.c"] = s

    # ---- UART: non-blocking line reader
    files["uart_protocol.h"] = edit(files["uart_protocol.h"], [(
        "/** uart_recv_bytes()",
        "/** uart_try_read_line() - non-blocking: collects bytes, returns 1 once a full line is in buf (CR/LF stripped). */\n"
        "int uart_try_read_line(char *buf, int max);\n\n/** uart_recv_bytes()")], "uart_protocol.h")
    files["uart_protocol.c"] = edit(files["uart_protocol.c"], [(
        "void uart_read_line(char *buf, int max) {",
        r"""int uart_try_read_line(char *buf, int max) {
    static char acc[UART_LINE_MAX];
    static int n = 0;
    while (XUartPs_IsReceiveData(g_uart.Config.BaseAddress)) {
        char c = (char)XUartPs_RecvByte(g_uart.Config.BaseAddress);
        if (c == '\n' || c == '\r') {
            if (n == 0) continue;
            acc[n] = '\0';
            int len = n < max - 1 ? n : max - 1;
            memcpy(buf, acc, (size_t)len);
            buf[len] = '\0';
            n = 0;
            return 1;
        }
        if (n < UART_LINE_MAX - 1) acc[n++] = c;
    }
    return 0;
}

void uart_read_line(char *buf, int max) {""")], "uart_protocol.c")

    # ---- main: MIC:1
    m = files["main.c"]
    m = edit(m, [
        ('#include "inference.h"', '#include "inference.h"\n#include "audio_loop.h"'),
        ("MineBoros - Mamba spectrum classifier on Ouroboros", "Ouroboros fault monitor - Mamba on the accelerator, MAX9814 microphone"),
        ("Commands: SPEC / IMG / INFO / LOADW  (921600 baud)", "Commands: MIC / SPEC / IMG / INFO / LOADW  (921600 baud)"),
        ("static void handle_image(const char *hdr) {",
         r"""// MIC:1 - stream the microphone: F: frames + D: decisions until MIC:0 (see faultmon/protocol.py)
static void handle_mic(void) {
    if (!audio_model_ok(&g_model)) {
        uart_send_str("E:WRONG_MODEL\n");          // push a fault-monitor .ouro first (the app does this itself)
        return;
    }
    if (audio_stream(&g_model, SSM_BASE_ADDR) < 0)
        uart_send_str("E:NO_MIC\n");               // the bitstream has no microphone block (rtl/add_mic_to_bd.tcl)
}

static void handle_image(const char *hdr) {"""),
        ('if (strncmp(hdr, "SPEC:", 5) == 0)        handle_spec(hdr);',
         'if (strcmp(hdr, "MIC:1") == 0)             handle_mic();\n        else if (strcmp(hdr, "MIC:0") == 0)        { /* not streaming: nothing to stop */ }\n'
         '        else if (strncmp(hdr, "SPEC:", 5) == 0)   handle_spec(hdr);'),
    ], "main.c")
    files["main.c"] = m

    for name, text in files.items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
    print("fault-monitor firmware sources written to", OUT)


if __name__ == "__main__":
    main()
