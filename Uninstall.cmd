@echo off
rem Nekoro PoE2 Helper: removes the Start menu and Start with Windows shortcuts.
rem Quit the program first (right click its tray icon, Quit), then delete this folder.
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Nekoro PoE2 Helper.lnk" 2>nul
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Nekoro PoE2 Helper.lnk" 2>nul
echo Shortcuts removed. You can now delete this folder.
echo Your settings are in %LOCALAPPDATA%\Nekoro PoE2 Helper. Delete that folder too if you do not want to keep them.
pause
