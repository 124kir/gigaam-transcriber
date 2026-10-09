@echo on
chcp 65001 >nul
powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -NoExit -Command ^
  "& 'O:\AI\Whisper\venv\Scripts\Activate.ps1'; python 'O:\AI\Whisper\transcribe_gui.py'"
