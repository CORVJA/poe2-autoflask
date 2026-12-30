@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo   Compilando PoE 2 Auto Flask para Windows
echo ==========================================
py -3 -m pip install --upgrade pip
if errorlevel 1 goto erro
py -3 -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto erro
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name PoE2_AutoFlask --collect-all cv2 --collect-all mss --collect-all pyautogui --collect-all PIL poe2_autoflask.py
if errorlevel 1 goto erro
echo.
echo Compilacao concluida. O executavel esta em:
echo %CD%\dist\PoE2_AutoFlask.exe
pause
exit /b 0
:erro
echo.
echo Ocorreu um erro durante a compilacao. Confira as mensagens acima.
pause
exit /b 1
