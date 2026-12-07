@echo off
cd /d "%~dp0"
if not exist "node_modules\whatsapp-web.js" (
  echo Primeira vez nesta pasta: instalando os pacotes do robo, aguarde...
  set PUPPETEER_SKIP_DOWNLOAD=true
  call npm install
  python -m pip install -q -r requirements.txt
)
echo Abrindo os 3 programas (uma janela preta para cada)...
start "Robo 1 - Baixador" /D "%~dp0" cmd /k robo1.bat
timeout /t 3 /nobreak >nul
start "Robo 2 - Leitor" /D "%~dp0" cmd /k python leitor.py
timeout /t 3 /nobreak >nul
start "Painel de Baixas" /D "%~dp0" cmd /k python painel.py
timeout /t 3 /nobreak >nul
