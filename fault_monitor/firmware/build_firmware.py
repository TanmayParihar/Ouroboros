#!/usr/bin/env python3
"""Build the fault-monitor firmware ELF with the Vitis 2025.1 Python CLI (same trick as MineBoros/firmware/build_firmware.py).

    vitis -s firmware\build_firmware.py        (normally via deploy_board.bat)

Runs the v2 build script with this folder's paths: sources firmware/src, workspace firmware/vitis_ws, ELF in
firmware/build.  The hardware platform is the XSA of the MERGED design (vivado_proj/ouroboros.xsa after
rtl/add_mic_to_bd.bat), so the mic block's address is in the BSP.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FM = HERE.parent
V2 = FM.parents[1]
V2_BUILD = V2 / "firmware" / "build_firmware.py"
os.environ.setdefault("OURO_XSA", str(V2.parent / "vivado_proj" / "ouroboros.xsa"))

g = {"__name__": "faultmon_build", "__file__": str(HERE / "build_firmware.py")}
exec(compile(V2_BUILD.read_text(encoding="utf-8"), str(V2_BUILD), "exec"), g)
assert Path(g["SRC_DIR"]) == HERE / "src" and Path(g["WS_DIR"]) == HERE / "vitis_ws", (g["SRC_DIR"], g["WS_DIR"])

if __name__ == "__main__":
    try:
        raise SystemExit(g["main"]())
    except Exception as exc:                                # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
