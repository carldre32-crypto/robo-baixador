@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   Instalador dos Robos de Baixa
echo   (rode uma vez em cada computador novo)
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo Instalando Python...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
) else ( echo [ok] Python ja instalado )

where git >nul 2>nul
if errorlevel 1 (
  echo Instalando Git...
  winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements
) else ( echo [ok] Git ja instalado )

where node >nul 2>nul
if errorlevel 1 (
  echo Instalando Node.js...
  winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements
) else ( echo [ok] Node.js ja instalado )

if exist "tesseract\tesseract.exe" (
  echo [ok] Tesseract ja esta dentro da pasta
) else (
  if not exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
    echo Instalando Tesseract...
    winget install -e --id UB-Mannheim.TesseractOCR --accept-package-agreements --accept-source-agreements
  )
  if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
    echo Copiando o Tesseract para dentro da pasta do robo...
    xcopy "C:\Program Files\Tesseract-OCR" "tesseract\" /E /I /Q /Y >nul
  )
)

echo.
echo Atualizando o PATH desta janela...
set "PATH=%PATH%;%LOCALAPPDATA%\Programs\Python\Python312;%LOCALAPPDATA%\Programs\Python\Python312\Scripts;C:\Program Files\nodejs"

echo Instalando pacotes do Python...
python -m pip install -r requirements.txt
echo Instalando pacotes do Node...
set PUPPETEER_SKIP_DOWNLOAD=true
call npm install

echo.
echo ============================================
echo   Pronto! Agora e so abrir o INICIAR ROBOS.bat
echo   (se algo deu erro, feche e abra este instalador de novo)
echo ============================================
pause
