@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Starting ComfyUI (local 6GB mode) ===
start "ComfyUI" /min cmd /c "cd /d "%~dp0comfy\ComfyUI_windows_portable" && python_embeded\python.exe -s ComfyUI\main.py --listen 127.0.0.1 --port 8188 --lowvram --reserve-vram 1.0"
echo === Starting API backend on port 8000 ===
echo Phone backend URL (fill this in the app -^> My -^> Backend Settings):
set "LANIP="
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do set "LANIP=%%a"
set "LANIP=%LANIP: =%"
if defined LANIP echo    http://%LANIP%:8000
echo Note: CosyVoice2 clone (8899) and whisper-small ASR are started on demand
echo       by the backend after ComfyUI unloads, to avoid 6GB VRAM conflicts.
cd /d "%~dp0backend"
python -m uvicorn main:app --host 0.0.0.0 --port 8000
