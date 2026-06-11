#!/usr/bin/env python3
"""Create the Ouroboros Vitis platform and bare-metal application.

This uses the supported Vitis 2025.1 Python CLI instead of the deprecated
XSCT project-management APIs, which currently stall while launching the
embedded Vitis backend on this machine.
"""

from __future__ import annotations

import glob
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import vitis


REPO_ROOT = Path(__file__).resolve().parents[1]
XSA_FILE = REPO_ROOT / "vivado_proj" / "ouroboros.xsa"
SRC_DIR = REPO_ROOT / "vitis_app" / "src"
GEN_EMBEDDED_MODEL = REPO_ROOT / "vitis_app" / "generate_embedded_model.py"
WS_DIR = REPO_ROOT / "vitis_app" / "vitis_ws"

PLATFORM_NAME = "hw_platform"
PROC_NAME = "ps7_cortexa9_0"
DOMAIN_NAME = "ouroboros_standalone"
APP_NAME = "ouroboros_app"


def banner() -> None:
    print("===================================================")
    print("Ouroboros Vitis Project Creator")
    print(f"  XSA  : {XSA_FILE.as_posix()}")
    print(f"  Src  : {SRC_DIR.as_posix()}")
    print(f"  WS   : {WS_DIR.as_posix()}")
    print("===================================================")


def require_path(path: Path, what: str) -> None:
    if not path.exists():
        raise FileNotFoundError(f"{what} not found: {path}")


def is_retryable_workspace_error(exc: BaseException) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if isinstance(exc, OSError):
        return getattr(exc, "winerror", None) in {5, 32, 145}
    return False


def reset_workspace() -> None:
    if WS_DIR.exists():
        print(f"Removing previous generated workspace: {WS_DIR.as_posix()}")
        last_error = None
        for attempt in range(30):
            try:
                shutil.rmtree(WS_DIR, onexc=clear_readonly_and_retry)
                break
            except OSError as exc:
                last_error = exc
                if not is_retryable_workspace_error(exc):
                    raise
                if attempt == 29:
                    raise
                print("Workspace still locked by a previous Vitis process, waiting...")
                time.sleep(2)
        else:
            raise last_error
    WS_DIR.mkdir(parents=True, exist_ok=True)


def clear_readonly_and_retry(func, path, excinfo) -> None:
    exc = excinfo[1] if isinstance(excinfo, tuple) else excinfo
    if isinstance(exc, PermissionError) and getattr(exc, "winerror", None) != 32:
        os.chmod(path, stat.S_IWRITE)
        func(path)
        return
    raise exc


def find_single(pattern: str) -> Path:
    matches = [Path(p) for p in glob.glob(pattern, recursive=True)]
    if not matches:
        raise FileNotFoundError(f"No files matched: {pattern}")
    matches.sort()
    return matches[0]


def generate_embedded_model_source() -> None:
    require_path(GEN_EMBEDDED_MODEL, "Embedded model generator")
    print(f"Generating embedded model source via {GEN_EMBEDDED_MODEL.as_posix()} ...")
    subprocess.run([sys.executable, str(GEN_EMBEDDED_MODEL)], check=True)


def main() -> int:
    banner()
    require_path(XSA_FILE, "XSA")
    require_path(SRC_DIR, "Source directory")
    generate_embedded_model_source()

    reset_workspace()

    client = vitis.create_client()
    try:
        client.set_workspace(str(WS_DIR))

        print(f"Creating hardware platform '{PLATFORM_NAME}' from {XSA_FILE.as_posix()} ...")
        platform = client.create_platform_component(
            name=PLATFORM_NAME,
            hw_design=str(XSA_FILE),
            cpu=PROC_NAME,
            os="standalone",
            domain_name=DOMAIN_NAME,
        )

        domain = platform.get_domain(DOMAIN_NAME)
        print(f"Configuring standalone domain '{DOMAIN_NAME}' ...")
        domain.set_lib("xilffs")
        # Required for paths like "0:/weights/layer_3/in_proj_w.bin".
        domain.set_config("lib", "XILFFS_use_lfn", "1", "xilffs")

        print(f"Building platform '{PLATFORM_NAME}' ...")
        platform.build()

        platform_xpfm = find_single(str(WS_DIR / PLATFORM_NAME / "**" / "*.xpfm"))
        print(f"Resolved platform export: {platform_xpfm.as_posix()}")

        print(f"Creating application '{APP_NAME}' ...")
        app = client.create_app_component(
            name=APP_NAME,
            platform=str(platform_xpfm),
            domain=DOMAIN_NAME,
            template="empty_application",
        )

        source_files = sorted(path.name for path in SRC_DIR.iterdir() if path.is_file())
        if not any(Path(name).suffix in {".c", ".cc", ".cpp", ".cxx", ".s", ".S"} for name in source_files):
            raise RuntimeError("No compilable application sources were found in vitis_app/src")

        app_location = WS_DIR / APP_NAME
        print(f"Importing application sources into {app_location.as_posix()} ...")
        app.import_files(from_loc=str(SRC_DIR), files=source_files)

        # Add math library to UserConfig.cmake (required for expf, sqrtf)
        user_config_path = app_location / "src" / "UserConfig.cmake"
        if user_config_path.exists():
            print("Adding math library (-lm) to UserConfig.cmake ...")
            with open(user_config_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            
            # Find and modify USER_LINK_LIBRARIES
            new_lines = []
            in_link_libraries = False
            for line in lines:
                if "set(USER_LINK_LIBRARIES" in line:
                    in_link_libraries = True
                    new_lines.append(line)
                    continue
                if in_link_libraries:
                    if line.strip() == ")":
                        # Add "m" before the closing parenthesis
                        new_lines.append('"m"\n')
                        in_link_libraries = False
                    new_lines.append(line)
                else:
                    new_lines.append(line)
            
            with open(user_config_path, "w", encoding="utf-8") as f:
                f.writelines(new_lines)

        print(f"Building application '{APP_NAME}' ...")
        app.build()

        elf_path = find_single(str(app_location / "**" / "*.elf"))
        print()
        print("===================================================")
        print("Build SUCCESSFUL")
        print(f"  ELF : {elf_path.as_posix()}")
        print("===================================================")
        print()
        print("Next steps:")
        print("  1. In Vitis, launch the hardware with the generated XSA/ELF over JTAG.")
        print("  2. No SD card is required for that JTAG/Vitis run; the model is embedded in the ELF.")
        print("  3. If you still want standalone boot, create BOOT.bin with FSBL + bitstream + application ELF.")
        return 0
    finally:
        vitis.dispose()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
