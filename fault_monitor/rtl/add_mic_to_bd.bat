@echo off
rem ============================================================================
rem  add_mic_to_bd.bat - merge the MAX9814 / XADC microphone block into the Ouroboros design and rebuild (about 10 min)
rem
rem    rtl\add_mic_to_bd.bat            uses the repo root four levels above this folder (override: set OURO_REPO=G:/path)
rem
rem  Close the Vivado GUI first.  The old bitstream/XSA are saved once to vivado_proj\backup_before_mic\.
rem  Vivado on some machines now and then fails to read one of its own files at random; the script retries the whole run.
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"
set "HERE=%CD%"
set "PAUSE_END=0"
echo %CMDCMDLINE% | find /i " /c " >nul && set "PAUSE_END=1"
set "XIL=G:\Xilinx\2025.1"
if not exist "%XIL%\Vivado\settings64.bat" set "XIL=C:\Xilinx\2025.1"
if not exist "%XIL%\Vivado\settings64.bat" ( echo ERROR: Vivado 2025.1 not found in G:\Xilinx or C:\Xilinx & goto :end )
call "%XIL%\Vivado\settings64.bat" >nul 2>&1
if not defined OURO_REPO for %%I in ("%HERE%\..\..\..\..") do set "OURO_REPO=%%~fI"
set "OURO_REPO=%OURO_REPO:\=/%"
set "OURO_MIC_RTL=%HERE:\=/%"
echo repo: %OURO_REPO%
if not exist "%OURO_REPO%/vivado_proj/ouroboros.xpr" ( echo ERROR: no vivado_proj\ouroboros.xpr under %OURO_REPO% & goto :end )

call "%HERE%\run_sim.bat"
if errorlevel 1 ( echo SIMULATION FAILED - not building & goto :end )

set TRY=0
:again
set /a TRY+=1
echo.
echo === Vivado run %TRY% of 3 (about 10 minutes, please wait) ===
if exist merge.log del merge.log
call vivado -mode batch -nojournal -log merge.log -source "%HERE%\add_mic_to_bd.tcl" >nul 2>&1
findstr /C:"MIC-MERGE OK" merge.log >nul && goto :ok
findstr /C:"MIC-MERGE ERROR" merge.log
if %TRY% GEQ 3 ( echo MERGE FAILED - see rtl\merge.log & goto :end )
echo retrying ...
goto :again

:ok
findstr /C:"ADDRMAP" /C:"WNS" merge.log
echo ok > "%HERE%\merged.ok"
echo.
echo MERGE OK: new vivado_proj\ouroboros.bit and ouroboros.xsa.  Next: deploy_board.bat

:end
if not defined NOPAUSE if "%PAUSE_END%"=="1" pause
