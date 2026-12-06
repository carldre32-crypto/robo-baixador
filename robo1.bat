@echo off
cd /d "%~dp0"
title Robo 1 - Baixador
:volta
call npm start
echo.
echo Robo 1 parou. Abrindo de novo em 10 segundos... (feche esta janela para parar de vez)
timeout /t 10 /nobreak >nul
goto volta
