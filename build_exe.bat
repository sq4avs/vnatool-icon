@echo off
REM ============================================================
REM  build_exe.bat - automatyczna budowa VNATool.exe z ikona
REM  wykresu Smitha (zamiast domyslnej "dyskietki" Windows)
REM ============================================================
cd /d "%~dp0"

echo ============================================
echo  VNATool - budowanie pliku .exe z ikona
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [BLAD] Nie znaleziono Pythona w PATH. Zainstaluj Pythona z python.org
    echo        i zaznacz opcje "Add Python to PATH".
    pause
    exit /b 1
)

echo [1/4] Sprawdzanie / instalacja bibliotek programu (numpy, scipy, matplotlib, scikit-rf)...
python -m pip install --upgrade numpy scipy matplotlib scikit-rf
if errorlevel 1 (
    echo [BLAD] Nie udalo sie zainstalowac bibliotek programu.
    pause
    exit /b 1
)

echo.
echo [2/4] Sprawdzanie / instalacja PyInstaller i Pillow (do ikony)...
python -m pip show pyinstaller >nul 2>nul
if errorlevel 1 (
    python -m pip install --upgrade pyinstaller
    if errorlevel 1 (
        echo [BLAD] Nie udalo sie zainstalowac PyInstaller.
        pause
        exit /b 1
    )
) else (
    echo       PyInstaller juz zainstalowany.
)
python -m pip show pillow >nul 2>nul
if errorlevel 1 (
    python -m pip install --upgrade pillow
)

echo.
echo [3/4] Generowanie pliku ikony vna_icon.ico (jesli brakuje)...
python -c "import VNATool as m; m.ensure_icon_files(); print('Ikona OK:', m.ICON_ICO_PATH)"
if errorlevel 1 (
    echo [BLAD] Nie udalo sie wygenerowac ikony.
    pause
    exit /b 1
)

echo.
echo [4/4] Budowanie VNATool.exe (PyInstaller)...
python -m PyInstaller --onefile --windowed --icon=vna_icon.ico --name VNATool VNATool.py

if errorlevel 1 (
    echo.
    echo [BLAD] Budowanie nie powiodlo sie - sprawdz komunikaty powyzej.
    pause
    exit /b 1
)

echo.
echo ============================================
echo  GOTOWE! Plik wynikowy: dist\VNATool.exe
echo ============================================
pause
