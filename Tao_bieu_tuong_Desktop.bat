@echo off
rem Tao bieu tuong "Bot DTCL" ngoai Desktop (chay mot lan). Sau do bam dup bieu tuong de mo app.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m tftbot shortcut
) else (
  python -m tftbot shortcut
)
pause
