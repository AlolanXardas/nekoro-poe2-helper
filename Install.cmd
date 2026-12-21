@echo off
rem Nekoro PoE2 Helper: adds a Start menu shortcut and starts the program.
rem An older version that is running is closed, and its settings are taken over.
rem To remove the program: Uninstall.cmd, then delete this folder.
setlocal
set "APP=%~dp0"
if not exist "%APP%runtime\pythonw.exe" (
    echo The runtime folder is missing. Unpack the whole zip first, then run Install.cmd again.
    pause
    exit /b 1
)
powershell -NoProfile -Command "$ErrorActionPreference = 'Stop'; $q = [string][char]34; $sh = New-Object -ComObject WScript.Shell; $menu = [IO.Path]::Combine([Environment]::GetFolderPath('Programs'), 'Nekoro PoE2 Helper.lnk'); $auto = [IO.Path]::Combine([Environment]::GetFolderPath('Startup'), 'Nekoro PoE2 Helper.lnk'); $old = @(); foreach ($l in $menu, $auto) { if (Test-Path -LiteralPath $l) { $old += $sh.CreateShortcut($l).WorkingDirectory } }; $env:NEKORO_OLD = $old -join [char]124; $env:NEKORO_INSTALL = '1'; $s = $sh.CreateShortcut($menu); $s.TargetPath = $env:APP + 'runtime\pythonw.exe'; $s.Arguments = $q + $env:APP + 'Nekoro PoE2 Helper.pyw' + $q; $s.WorkingDirectory = $env:APP; $s.IconLocation = $env:APP + 'assets\icon.ico'; $s.Description = 'Nekoro PoE2 Helper'; $s.Save(); if (Test-Path -LiteralPath $auto) { Copy-Item -LiteralPath $menu -Destination $auto -Force }; $p = New-Object Diagnostics.ProcessStartInfo $s.TargetPath, $s.Arguments; $p.WorkingDirectory = $env:APP; [void][Diagnostics.Process]::Start($p)"
if errorlevel 1 (
    echo Could not create the Start menu shortcut or start the program.
    pause
    exit /b 1
)
echo Start menu shortcut created: Nekoro PoE2 Helper
