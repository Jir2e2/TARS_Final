@echo off
chcp 65001 > nul
setlocal
cd /d %~dp0
echo === Сборка TARS.exe
.venv\Scripts\python.exe tools\build.py
if errorlevel 1 (
  echo Сборка не удалась.
  exit /b 1
)
echo.
echo Готово. Файл: dist\TARS.exe
echo Папка Data создаётся рядом с TARS.exe при первом запуске.
exit /b 0