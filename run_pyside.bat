@echo off
setlocal
echo ========================================================
echo        CADANEST - PySide6 Desktop Workstation
echo ========================================================

set "FC_BIN="

if exist "C:\Users\1303r\Desktop\PROJECTS\FreeCAD_1.1.4-Windows-x86_64-py311\bin\python.exe" (
    set "FC_BIN=C:\Users\1303r\Desktop\PROJECTS\FreeCAD_1.1.4-Windows-x86_64-py311\bin"
) else if exist "C:\Users\%USERNAME%\Desktop\PROJECTS\FreeCAD_1.1.4-Windows-x86_64-py311\bin\python.exe" (
    set "FC_BIN=C:\Users\%USERNAME%\Desktop\PROJECTS\FreeCAD_1.1.4-Windows-x86_64-py311\bin"
) else if exist "C:\Users\rosha\Desktop\PROJECTS\FreeCAD_1.1.4-Windows-x86_64-py311\bin\python.exe" (
    set "FC_BIN=C:\Users\rosha\Desktop\PROJECTS\FreeCAD_1.1.4-Windows-x86_64-py311\bin"
) else if exist "C:\Users\gaash\Desktop\Projects\FreeCAD_1.1.1-Windows-x86_64-py311\bin\python.exe" (
    set "FC_BIN=C:\Users\gaash\Desktop\Projects\FreeCAD_1.1.1-Windows-x86_64-py311\bin"
) else if exist "C:\Users\%USERNAME%\Desktop\Projects\FreeCAD_1.1.1-Windows-x86_64-py311\bin\python.exe" (
    set "FC_BIN=C:\Users\%USERNAME%\Desktop\Projects\FreeCAD_1.1.1-Windows-x86_64-py311\bin"
) else if exist "C:\Users\%USERNAME%\Desktop\Cadanest\FreeCAD_1.1.1-Windows-x86_64-py311\bin\python.exe" (
    set "FC_BIN=C:\Users\%USERNAME%\Desktop\Cadanest\FreeCAD_1.1.1-Windows-x86_64-py311\bin"
)

if not defined FC_BIN (
    echo [ERROR] FreeCAD Python environment not found!
    pause
    exit /b 1
)

echo [OK] Using Python: %FC_BIN%\python.exe
set "PATH=%FC_BIN%;%PATH%"
cd /d "%~dp0"
"%FC_BIN%\python.exe" app_pyside.py %*
endlocal
