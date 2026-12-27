@echo off
chcp 65001 >nul

schtasks /Create /TN "MDaily2026-AutoUpdate" /TR "\"C:\src\gitprojects\mdaily2026\run_mdaily.bat\"" /SC DAILY /ST 09:00 /F

if %errorlevel% equ 0 (
  echo 已建立每日 09:00 自動更新排程。
) else (
  echo 排程建立失敗，請以系統管理員身分執行。
)
pause
