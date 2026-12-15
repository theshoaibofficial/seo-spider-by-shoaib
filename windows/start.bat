@echo off
title SEO Spider by Shoaib
cd /d "%~dp0"
if not exist "python\python.exe" (
  echo Please right-click the ZIP and choose "Extract All" first, then run this file from the extracted folder.
  pause
  exit /b 1
)
echo Starting SEO Spider by Shoaib...
"python\python.exe" -X utf8 -W ignore launcher.py
if errorlevel 1 (
  echo.
  echo Something went wrong. Please send a photo of this window.
  pause
)
