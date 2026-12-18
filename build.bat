@echo off
pyinstaller --noconfirm yanktrackmachine.spec
if errorlevel 1 exit /b %errorlevel%
if not exist "dist\yanktrackmachine.exe" (
    echo Expected dist\yanktrackmachine.exe was not created.
    exit /b 1
)
echo Built dist\yanktrackmachine.exe
