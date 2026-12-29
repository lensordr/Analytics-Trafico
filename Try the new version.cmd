@echo off
rem Test version: a copy of the data on this computer, never the real app. Keep this window open while you try it.
cd /d "%~dp0"
start "" http://localhost:5050
"..\MalcomTrans\.venv\Scripts\python.exe" demo\run.py --port 5050
pause
