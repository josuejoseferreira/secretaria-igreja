@echo off
REM Gera e verifica a base demonstrativa (banco secretaria_demo). Veja docs\BASE_DEMONSTRATIVA.md
cd /d "%~dp0"
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
python gerar_base_demonstrativa.py %*
pause
