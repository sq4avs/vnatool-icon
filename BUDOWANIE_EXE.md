# Budowanie VNATool.exe z ikoną wykresu Smitha

Ikona widoczna w Eksploratorze Windows (zanim uruchomisz program) oraz na pasku
zadań **nie** jest ustawiana przez sam skrypt Pythona — to Windows pokazuje
domyślną ikonę "dyskietki" dla każdego pliku `.exe` zbudowanego bez podania
własnej ikony. Trzeba ją wskazać przy budowaniu pliku `.exe` narzędziem
PyInstaller.

W repozytorium jest gotowy plik **`vna_icon.ico`** (wykres Smitha, wielkości
16/32/48/64/128/256 px) — wystarczy podać go przy budowaniu.

## Najprostszy sposób: build_exe.bat (automatycznie)

1. Pobierz do jednego folderu pliki: `VNATool.py`, `vna_icon.ico`, `build_exe.bat`.
2. Kliknij dwukrotnie `build_exe.bat`.
3. Skrypt sam zainstaluje PyInstaller (jeśli brak), wygeneruje ikonę i zbuduje
   plik wynikowy w `dist\VNATool.exe` — z ikoną wykresu Smitha zamiast
   domyślnej "dyskietki".

## Ręcznie (opcjonalnie)

### Instalacja PyInstaller (jednorazowo)

```
pip install pyinstaller pillow
```

### Budowanie .exe z ikoną

Uruchom w folderze z `VNATool.py` i `vna_icon.ico`:

```
pyinstaller --onefile --windowed --icon=vna_icon.ico --name VNATool VNATool.py
```

- `--onefile` – jeden plik .exe
- `--windowed` – bez czarnego okna konsoli
- `--icon=vna_icon.ico` – ikona Smitha zarówno w Eksploratorze, jak i po
  uruchomieniu (zastępuje domyślną "dyskietkę")
- `--name VNATool` – nazwa wynikowego pliku: `dist/VNATool.exe`

Gotowy plik pojawi się w folderze `dist/VNATool.exe`.

## Uwaga

Jeśli po zbudowaniu .exe Eksplorator Windows nadal pokazuje starą ikonę,
to zwykle cache ikon Windows – pomaga: usunięcie starego `.exe`, zbudowanie
na nowo pod inną nazwą, lub wyczyszczenie cache ikon (`ie4uinit.exe -show`
albo restart Eksploratora).
