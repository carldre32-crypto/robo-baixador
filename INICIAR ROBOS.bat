@echo off
cd /d "%~dp0"
start "Robo 1 - Baixador" cmd /k npm start
start "Robo 2 - Leitor" cmd /k python leitor.py
start "Painel de Baixas" cmd /k python painel.py
