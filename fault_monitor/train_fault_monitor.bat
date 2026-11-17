@echo off
rem ============================================================================
rem  train_fault_monitor.bat - data -> windows -> train rule-based, CNN and Mamba -> comparison table   (about 45-60 min)
rem
rem    train_fault_monitor.bat                  everything (skips steps whose output already exists)
rem    train_fault_monitor.bat --quick          tiny schedule to test the pipeline (minutes)
rem    train_fault_monitor.bat --layers 4 ...   any other train_all.py option is passed through
rem
rem  Steps: 1 download (only what is missing)  2 build the 15 kHz waveform cache  3 generate the windows
rem         4 train + evaluate (writes models\fault_ssm.ouro, fault_cnn.pt, fault_rule.json, results\compare_fault.md)
rem  Everything is resumable: training checkpoints live in checkpoints\, Ctrl+C is safe, run it again to continue.
rem ============================================================================
setlocal EnableExtensions
title Fault monitor - training
cd /d "%~dp0"
where python >nul 2>&1 || ( echo ERROR: python not found & exit /b 1 )

if not exist data\raw\dcase_fan\dev_data_fan.zip.ok goto :dl
if not exist data\raw\dcase_valve\dev_data_valve.zip.ok goto :dl
if not exist data\raw\dcase_pump\dev_data_pump.zip.ok goto :dl
if not exist data\raw\dcase_slider\dev_data_slider.zip.ok goto :dl
if not exist data\raw\librispeech\dev-clean.tar.gz.ok goto :dl
if not exist data\raw\esc50\ESC-50-master.zip.ok goto :dl
goto :cache
:dl
echo.
echo [1/4] Downloading the datasets (resumable; DCASE 4.4 GB + LibriSpeech 0.3 GB + ESC-50 0.6 GB) ...
python scripts\download_data.py || exit /b 1

:cache
if exist data\cache\machine_valve.json if exist data\cache\speech.json if exist data\cache\esc.json goto :sets
echo.
echo [2/4] Building the waveform cache (about 5 min) ...
python scripts\build_cache.py || exit /b 1

:sets
if exist data\sets\train.npz if exist data\sets\val.npz if exist data\sets\test.npz goto :train
echo.
echo [3/4] Generating training / validation / test windows (about 5 min) ...
python scripts\make_dataset.py --n-train 60000 --n-val 4000 --n-cond 120 --workers 8 || exit /b 1

:train
echo.
echo [4/4] Training and evaluating ...
python scripts\train_all.py %* || exit /b 1
echo.
echo ============================================================
echo   DONE.  Results: results\compare_fault.md
echo   Next:  run_app.bat        (live dashboard)
echo ============================================================
if not defined NOPAUSE pause
