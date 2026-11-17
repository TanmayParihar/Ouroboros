@echo off
rem ============================================================================
rem  fault monitor deploy_board.bat - bake model -> build firmware -> program board -> verify
rem
rem    deploy_board.bat            build + program over JTAG + verify   (default)
rem    deploy_board.bat build      only build the ELF (no board needed)
rem    deploy_board.bat flash      skip the build: program the last ELF + verify
rem    deploy_board.bat verify     only run the board check (board already running)
rem
rem  Optional 2nd argument: model bundle (default models\fault_ssm.ouro).  Env: COMPORT=COM11, NOPAUSE=1
rem  Needs the MERGED bitstream (microphone block): run rtl\add_mic_to_bd.bat once first.
rem  Board: powered, USB-JTAG + USB-UART connected, boot mode = JTAG (BOOT_JUMPER_GUIDE.txt in the repo root),
rem  MAX9814 wired as in ouroboros_6g\mic_test\README.md.  Close PuTTY / the app first.
rem ============================================================================
setlocal EnableExtensions EnableDelayedExpansion
title Fault monitor - build and deploy to board
cd /d "%~dp0"
set "FM=%CD%"
for %%I in ("%FM%\..\..") do set "V2=%%~fI"
for %%I in ("%V2%\..") do set "REPO=%%~fI"
set "MODE=%~1"
if "%MODE%"=="" set "MODE=all"
set "MODEL=%~2"
if "%MODEL%"=="" set "MODEL=%FM%\models\fault_ssm.ouro"

set "PAUSE_END=0"
echo %CMDCMDLINE% | find /i " /c " >nul && set "PAUSE_END=1"
echo.
echo ============================================================
echo   Fault monitor - firmware build and deploy   [%MODE%]
echo ============================================================
if /i "%MODE%"=="verify" goto :verify

set "VSET="
for %%D in ("%XILINX_VITIS%" "G:\Xilinx\2025.1\Vitis" "C:\Xilinx\2025.1\Vitis" "D:\Xilinx\2025.1\Vitis") do (
    if exist "%%~D\settings64.bat" if not defined VSET set "VSET=%%~D\settings64.bat"
)
if not defined VSET ( echo ERROR: Vitis 2025.1 not found - set XILINX_VITIS & goto :fail )
call "%VSET%" >nul 2>&1
where python >nul 2>&1 || ( echo ERROR: python not found & goto :fail )

set "XSA=%REPO%\vivado_proj\ouroboros.xsa"
set "BIT=%REPO%\vivado_proj\ouroboros.runs\impl_1\ouroboros_system_wrapper.bit"
if not exist "%XSA%" ( echo ERROR: hardware design not found: %XSA% & goto :fail )
if not exist "%BIT%" ( echo ERROR: bitstream not found: %BIT% & goto :fail )
if not exist "%FM%\rtl\merged.ok" ( echo WARNING: rtl\add_mic_to_bd.bat has not been run on this repo - the bitstream may have no microphone block ^(the board will answer E:NO_MIC^) )
echo Model    : %MODEL%
if /i "%MODE%"=="flash" goto :program

echo.
echo [1/4] Deriving the firmware from MineBoros / ouroboros_v2 and embedding the model ...
python "%V2%\MineBoros\firmware\patch_firmware.py" || goto :fail
python "%FM%\scripts\gen_fe_tables.py" || goto :fail
python "%FM%\firmware\patch_firmware.py" || goto :fail
if exist "%MODEL%" (
    python "%V2%\firmware\generate_embedded_model.py" "%MODEL%" --out "%FM%\firmware\src\embedded_model_data.c" || goto :fail
) else (
    echo NOTE: %MODEL% not found - the board boots with the MineBoros model; the app pushes the right one over UART.
)

echo.
echo [2/4] Building the firmware with Vitis (a few minutes) ...
set "OURO_XSA=%XSA%"
call vitis -s "%FM%\firmware\build_firmware.py" || goto :fail
if not exist "%FM%\firmware\build\ouroboros_app.elf" ( echo ERROR: build produced no ELF & goto :fail )
if /i "%MODE%"=="build" goto :ok

:program
echo.
echo [3/4] Programming the board over JTAG ...
if not exist "%FM%\firmware\build\ouroboros_app.elf" ( echo ERROR: no ELF yet - run without 'flash' first & goto :fail )
set "OURO_BIT=%BIT%"
set "OURO_ELF=%FM%\firmware\build\ouroboros_app.elf"
set "OURO_INIT=%FM%\firmware\build\ps7_init.tcl"
call xsct "%V2%\firmware\jtag_program.tcl" || ( echo JTAG programming failed ^(cable, power, boot jumpers = JTAG^) & goto :fail )

:verify
echo.
echo [4/4] Checking the board: microphone, frames, decisions vs the bit-exact simulator ...
set "PORTARG="
if defined COMPORT set "PORTARG=--port %COMPORT%"
python "%FM%\scripts\board_check.py" --model "%MODEL%" %PORTARG%
if errorlevel 1 goto :fail

:ok
echo.
echo ============================================================
echo   DONE
echo ============================================================
if not defined NOPAUSE if "%PAUSE_END%"=="1" pause
exit /b 0

:fail
echo.
echo ============================================================
echo   FAILED - see the messages above
echo ============================================================
if not defined NOPAUSE if "%PAUSE_END%"=="1" pause
exit /b 1
