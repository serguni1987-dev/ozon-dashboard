@echo off
cd /d "%~dp0"
if not exist logs mkdir logs
py -m unitka.min_price_timer --renew-within 7 --apply --confirm RENEW-TIMER >> logs\renew_task.log 2>&1
if errorlevel 1 powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('Ozon min price renewal FAILED. See logs\renew_task.log','Ozon dashboard')"
