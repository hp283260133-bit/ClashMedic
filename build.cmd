@echo off
setlocal
cd /d "%~dp0"
for /f "usebackq delims=" %%v in (`uv run --locked python -c "import tomllib, pathlib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])"`) do set "VER=%%v"
if "%VER%"=="" exit /b 1
echo Building ClashMedic v%VER%...
uv run --locked pyinstaller --noconfirm --clean --windowed --onedir --distpath "dist\v%VER%" --name ClashMedic --icon assets\ClashMedic.ico app.py
if errorlevel 1 exit /b 1
copy /y README.md "dist\v%VER%\ClashMedic\README.md" >nul
copy /y LICENSE "dist\v%VER%\ClashMedic\LICENSE" >nul
"dist\v%VER%\ClashMedic\ClashMedic.exe" --smoke-test
if errorlevel 1 exit /b 1
