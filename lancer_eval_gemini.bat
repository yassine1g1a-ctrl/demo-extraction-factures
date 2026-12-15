@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
echo === Evaluation de la demo avec Gemini ===
echo.
if not exist .venv\Scripts\python.exe (
  echo Creation de lenvironnement Python...
  python -m venv .venv
)
call .venv\Scripts\activate.bat
echo Installation des dependances (deja faite = rapide)...
pip install -q -r requirements-dev.txt
echo.
python evaluate.py --extractor gemini > eval_gemini.txt
echo.
echo ================= RESULTAT =================
type eval_gemini.txt
echo.
echo Resultat enregistre dans eval_gemini.txt. Tu peux fermer cette fenetre.
pause
