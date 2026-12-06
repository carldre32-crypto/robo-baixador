@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Buscando a versao mais nova no GitHub...
where git >nul 2>nul
if errorlevel 1 (
  echo Instalando o Git...
  winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements
  set "PATH=%PATH%;C:\Program Files\Git\cmd"
)
if not exist ".git" (
  git init -q -b main
  git remote add origin https://github.com/carldre32-crypto/robo-baixador
)
git fetch origin main
if errorlevel 1 (
  echo.
  echo Nao consegui baixar. Se abriu uma janela do GitHub, faca o login e rode de novo.
  pause
  exit /b
)
git reset --hard origin/main
echo.
echo Atualizando pacotes...
python -m pip install -q -r requirements.txt
set PUPPETEER_SKIP_DOWNLOAD=true
call npm install --silent
echo.
echo Pronto! Fotos, marcacoes, login do WhatsApp e conversas.json foram mantidos.
echo Agora abra o INICIAR ROBOS.bat
pause
