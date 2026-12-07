@echo off
REM Builds "dist\Anki Slam.exe". Requires Python 3 from python.org.
python -m pip install --upgrade pyinstaller || goto :error
python -m PyInstaller --noconfirm --onefile --windowed --name "Anki Slam" --add-data "sounds;sounds" --add-data "assets;assets" --icon "assets\icon.ico" anki_slam.py || goto :error
echo.
echo Done! Your program is at dist\Anki Slam.exe
pause
exit /b 0
:error
echo Build failed.
pause
exit /b 1
