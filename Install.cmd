@echo off
rem Nekoro PoE2 Helper: adds a Start menu shortcut and starts the program.
rem Nothing else is changed. To remove it: Uninstall.cmd, then delete this folder.
setlocal
set "APP=%~dp0"
if not exist "%APP%runtime\pythonw.exe" (
    echo The runtime folder is missing. Unpack the whole zip first, then run Install.cmd again.
    pause
    exit /b 1
)
powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([IO.Path]::Combine([Environment]::GetFolderPath('Programs'), 'Nekoro PoE2 Helper.lnk')); $s.TargetPath = $env:APP + 'runtime\pythonw.exe'; $s.Arguments = '\"' + $env:APP + 'Nekoro PoE2 Helper.pyw\"'; $s.WorkingDirectory = $env:APP; $s.IconLocation = $env:APP + 'assets\icon.ico'; $s.Description = 'Nekoro PoE2 Helper'; $s.Save()"
if errorlevel 1 (
    echo Could not create the Start menu shortcut.
    pause
    exit /b 1
)
echo Start menu shortcut created: Nekoro PoE2 Helper
start "" "%APP%runtime\pythonw.exe" "%APP%Nekoro PoE2 Helper.pyw"
