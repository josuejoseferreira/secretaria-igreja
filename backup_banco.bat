@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (echo Execute instalar.bat primeiro. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python app.py backup
if errorlevel 1 (echo. & echo O BACKUP FALHOU. Veja a mensagem acima. & pause & exit /b 1)
echo.
echo Lembrete: guarde uma copia desta pasta FORA deste computador, em local protegido.
pause
