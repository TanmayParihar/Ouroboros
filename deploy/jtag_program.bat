@echo off
rem jtag_program.bat — double-click to program the Zynq over JTAG and run the app.
setlocal

set XSCT=G:\Xilinx\2025.1\Vitis\bin\xsct.bat
set SCRIPT=%~dp0jtag_program.tcl

if not exist "%XSCT%" (
    echo ERROR: xsct not found at %XSCT%
    echo Edit this .bat and point XSCT at your Vitis install.
    pause
    exit /b 1
)

echo Running XSCT JTAG deploy...
call "%XSCT%" "%SCRIPT%"

echo.
if errorlevel 1 (
    echo DEPLOY FAILED - see messages above.
) else (
    echo DEPLOY OK - board is running.
)
pause
