@echo off
rem ============================================================================
rem  run_sim.bat - simulate the microphone AXI block (mic_axi_core + tb\tb_mic_axi.sv) with Vivado xsim
rem  Prints PASS/FAIL lines and "RESULTS: n checks, m errors".  Exit code 0 only if there were no errors.
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"
set "VBIN="
for %%D in ("%XILINX_VIVADO%\bin" "G:\Xilinx\2025.1\Vivado\bin" "C:\Xilinx\2025.1\Vivado\bin") do (
    if exist "%%~D\xvlog.bat" if not defined VBIN set "VBIN=%%~D"
)
if not defined VBIN ( echo ERROR: Vivado 2025.1 not found. Set XILINX_VIVADO. & exit /b 1 )
set "PATH=%VBIN%;%PATH%"
if not exist sim_out mkdir sim_out
cd sim_out
if exist mic.log del mic.log
call xvlog -sv ..\mic_axi_core.v ..\tb\tb_mic_axi.sv > xvlog.out 2>&1
if errorlevel 1 ( type xvlog.out & echo ERROR: xvlog failed & exit /b 1 )
call xelab -debug off -timescale 1ns/1ps -s mic work.tb_mic_axi > xelab.out 2>&1
if errorlevel 1 ( type xelab.out & echo ERROR: xelab failed & exit /b 1 )
call xsim mic -runall -log mic.log > xsim.out 2>&1
findstr /B /C:"FAIL" /C:"RESULTS" /C:"ALL PASS" mic.log
findstr /B /C:"RESULTS" mic.log >nul || ( echo ERROR: testbench did not finish & exit /b 1 )
findstr /B /C:"FAIL" mic.log >nul && exit /b 1
echo.
echo SIMULATION OK
exit /b 0
