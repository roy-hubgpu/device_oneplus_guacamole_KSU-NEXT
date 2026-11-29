@echo off
rem Flash repacked KernelSU-Next boot image to active slot. Pass -TestBootOnly for safe one-time boot test.
set "PATH=D:\OnePlus7Pro-ColorOS17.0.1.201(los20261011-r2)\ColorOS17.0.1.201(los20261011-r2);%~dp0;%PATH%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Flash-KernelSU.ps1" %*
pause
