@echo off
setlocal

cd /d "%~dp0"

echo.
echo Synthetic Data Engine - Preset Runner
echo ====================================
echo.
echo Modes:
echo   1. Single scenario
echo   2. Full arc
echo   3. Queued comparison pairs
echo.
set /p MODE=Choose mode [1-3]: 

if "%MODE%"=="3" goto queued_pairs

echo.
echo Provider presets:
echo   openai
echo   anthropic
echo   gemini
echo   cohere
echo   deepseek
echo   grok
echo   mistral
echo.
set /p PRESET_A=Preset for Agent A: 
set /p PRESET_B=Preset for Agent B: 
set /p RUN_LABEL=Run label (optional): 

if "%RUN_LABEL%"=="" (
    set RUN_LABEL_FLAG=
) else (
    set RUN_LABEL_FLAG=--run-label "%RUN_LABEL%"
)

if "%MODE%"=="2" goto run_arc

echo.
echo Scenarios:
echo   v1
echo   mirrored
echo   combined
echo   relay-v1
echo   relay-v2
echo.
set /p SCENARIO=Scenario [v1]: 
if "%SCENARIO%"=="" set SCENARIO=v1

echo.
echo Running single scenario...
echo python run_agents.py --scenario %SCENARIO% --preset-a %PRESET_A% --preset-b %PRESET_B% %RUN_LABEL_FLAG%
echo.
python run_agents.py --scenario %SCENARIO% --preset-a %PRESET_A% --preset-b %PRESET_B% %RUN_LABEL_FLAG%
goto done

:run_arc
echo.
set /p REPEAT=How many full arcs? [1]: 
if "%REPEAT%"=="" set REPEAT=1
set /p STOP_ON_FAIL=Stop on fail? [y/N]: 
if /I "%STOP_ON_FAIL%"=="y" (
    set STOP_FLAG=--stop-on-fail
) else (
    set STOP_FLAG=
)

echo.
echo Running full arc...
echo python run_arc.py --preset-a %PRESET_A% --preset-b %PRESET_B% %RUN_LABEL_FLAG% --repeat %REPEAT% %STOP_FLAG%
echo.
python run_arc.py --preset-a %PRESET_A% --preset-b %PRESET_B% %RUN_LABEL_FLAG% --repeat %REPEAT% %STOP_FLAG%
goto done

:queued_pairs
echo.
echo Queued comparison pairs:
echo   1. Claude x GPT
echo   2. Claude x Grok
echo   3. GPT x Gemini
echo   4. DeepSeek x Claude
echo   5. Cohere x Mistral
echo   6. Mistral x GPT
echo   7. Gemini x Grok
echo.
echo Queue run type:
echo   1. Single scenario for each pair
echo   2. Full arc for each pair
echo.
set /p QUEUE_MODE=Choose queue run type [1-2]: 
if "%QUEUE_MODE%"=="" set QUEUE_MODE=2

set SCENARIO_FLAG=
if "%QUEUE_MODE%"=="1" (
    echo.
    echo Scenarios:
    echo   v1
    echo   mirrored
    echo   combined
    echo   relay-v1
    echo   relay-v2
    echo.
    set /p SCENARIO=Scenario [v1]: 
    if "%SCENARIO%"=="" set SCENARIO=v1
    set SCENARIO_FLAG=--scenario %SCENARIO%
)

echo.
set /p QUEUE_REPEAT=How many repeats per pair? [1]: 
if "%QUEUE_REPEAT%"=="" set QUEUE_REPEAT=1

set /p LABEL_PREFIX=Run label prefix [comparison]: 
if "%LABEL_PREFIX%"=="" set LABEL_PREFIX=comparison

set /p STOP_ON_FAIL=Stop each arc on fail? [y/N]: 
if /I "%STOP_ON_FAIL%"=="y" (
    set STOP_FLAG=--stop-on-fail
) else (
    set STOP_FLAG=
)

echo.
echo Starting queued comparisons...
echo.

if "%QUEUE_MODE%"=="1" goto queued_single

call :run_pair_arc anthropic openai claude_gpt
call :run_pair_arc anthropic grok claude_grok
call :run_pair_arc openai gemini gpt_gemini
call :run_pair_arc deepseek anthropic deepseek_claude
call :run_pair_arc cohere mistral cohere_mistral
call :run_pair_arc mistral openai mistral_gpt
call :run_pair_arc gemini grok gemini_grok
goto done

:queued_single
call :run_pair_single anthropic openai claude_gpt
call :run_pair_single anthropic grok claude_grok
call :run_pair_single openai gemini gpt_gemini
call :run_pair_single deepseek anthropic deepseek_claude
call :run_pair_single cohere mistral cohere_mistral
call :run_pair_single mistral openai mistral_gpt
call :run_pair_single gemini grok gemini_grok
goto done

:run_pair_arc
echo.
echo ------------------------------------------------------------
echo Running arc pair: %3  A=%1  B=%2
echo ------------------------------------------------------------
python run_arc.py --preset-a %1 --preset-b %2 --run-label "%LABEL_PREFIX%_%3" --repeat %QUEUE_REPEAT% %STOP_FLAG%
exit /b

:run_pair_single
echo.
echo ------------------------------------------------------------
echo Running scenario pair: %3  A=%1  B=%2
echo ------------------------------------------------------------
python run_agents.py %SCENARIO_FLAG% --preset-a %1 --preset-b %2 --run-label "%LABEL_PREFIX%_%3"
exit /b

:done
echo.
echo Done.
pause
