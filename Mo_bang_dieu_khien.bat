@echo off
rem Mo bang dieu khien cua bot DTCL tren trinh duyet. De cua so nay mo trong luc dung bot.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m tftbot panel
) else (
  python -m tftbot panel
)
pause
