@echo off
rem ============================================================================
rem  train_3layer.bat - train the 3-layer Mamba (simulation only, no machine recordings) and compare it with the 2-layer one
rem
rem    train_3layer.bat                 about 1.5 h on an RTX 4070; resumable (Ctrl+C is safe, run it again to continue)
rem    train_3layer.bat --quick         2-epoch smoke test (minutes)
rem    train_3layer.bat --layers 4      the same for 4 layers (the firmware maximum)
rem
rem  Uses the same simulated data and chain profile as the current default model "nm"
rem  (data\sets\nm_*.npz, built with data\channel_profile_nomachine.npz); rebuilds them if missing.
rem  Plays NO audio and needs NO board.  Output: models\nm3_ssm.ouro (+ nm3_cnn.pt, nm3_rule.json), checkpoints\nm3_*
rem  Afterwards:  python -m fmapp --tag nm3     (the app pushes the model to the board itself)
rem ============================================================================
setlocal EnableExtensions
title Fault monitor - 3-layer Mamba training
cd /d "%~dp0"
where python >nul 2>&1 || ( echo ERROR: python not found & goto :end )

set "PAUSE_END=0"
echo %CMDCMDLINE% | find /i " /c " >nul && set "PAUSE_END=1"

set "LAYERS=3"
set "TAG=nm3"
echo %* | find /i "--layers 4" >nul && ( set "LAYERS=4" & set "TAG=nm4" )
if defined FM_TAG set "TAG=%FM_TAG%"

if not exist data\cache\machine_valve.json ( echo ERROR: waveform cache missing - run train_fault_monitor.bat once first & goto :end )
if not exist data\channel_profile_nomachine.npz ( echo ERROR: data\channel_profile_nomachine.npz missing - run:  python scripts\fit_channel.py --only-tags speech,human,ambient,foreign --out data\channel_profile_nomachine.npz & goto :end )

set "FM_CHANNEL_PROFILE=%CD%\data\channel_profile_nomachine.npz"
if exist data\sets\nm_train.npz if exist data\sets\nm_val.npz if exist data\sets\nm_test.npz goto :train
echo.
echo [1/3] Generating the simulated windows (about 5 min) ...
python scripts\make_dataset.py --n-train 60000 --n-val 4000 --n-cond 120 --workers 8 --prefix nm_ || goto :end

:train
echo.
echo [2/3] Training the %LAYERS%-layer Mamba, the matched CNN and the rule-based detector as set "%TAG%" ...
python scripts\train_all.py --prefix nm_ --tag %TAG% --layers %LAYERS% --only rule,ssm,cnn %*
if errorlevel 1 ( echo TRAINING FAILED - see above & goto :end )

echo.
echo [3/3] Comparing with the 2-layer model on the recorded real-chain frames (offline, no audio) ...
if exist data\real\laptop.npz if exist results\probe.npz (
    python scripts\eval_real.py nm %TAG%
) else (
    echo (no recordings found - skipped; the simulated comparison is in results\compare_nm_%TAG%.md)
)
echo.
echo ============================================================
echo   DONE.  Model: models\%TAG%_ssm.ouro        App:  python -m fmapp --tag %TAG%
echo   Make it the default only if it beats "nm" in the table above (machine columns).
echo ============================================================

:end
if not defined NOPAUSE if "%PAUSE_END%"=="1" pause
