@echo off
cd /d "%~dp0"
if not exist "node_modules\whatsapp-web.js" (
  echo Primeira vez nesta pasta: instalando os pacotes do robo, aguarde...
  set PUPPETEER_SKIP_DOWNLOAD=true
  call npm install
  python -m pip install -q -r requirements.txt
)
start "Robo 1 - Baixador" cmd /k robo1.bat
start "Robo 2 - Leitor" cmd /k python leitor.py
start "Painel de Baixas" cmd /k python painel.py
