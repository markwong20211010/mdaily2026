@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "C:\src\gitprojects\mdaily2026"

echo ======================================== >> run_log.txt
echo [%date% %time%] 開始更新澳門日報 >> run_log.txt

"C:\Application\python\python.exe" "C:\src\gitprojects\mdaily2026\fetch_mdaily.py" >> run_log.txt 2>&1

if %errorlevel% neq 0 (
  echo [%date% %time%] 更新失敗，錯誤代碼 %errorlevel% >> run_log.txt
  echo ======================================== >> run_log.txt
  exit /b %errorlevel%
)

echo [%date% %time%] 更新成功 >> run_log.txt

rem 若本目錄已是 git 倉庫，手動執行時順便同步到 GitHub
if exist ".git\" (
  git add -A
  git diff --cached --quiet
  if errorlevel 1 (
    git commit -m "chore: 本機手動更新澳門日報版面" >> run_log.txt 2>&1
  )
  git pull --rebase --autostash origin main >> run_log.txt 2>&1
  git push origin main >> run_log.txt 2>&1
  if errorlevel 1 (
    echo [%date% %time%] GitHub 同步失敗，請在 VS Code 手動 Sync >> run_log.txt
  ) else (
    echo [%date% %time%] 已同步到 GitHub >> run_log.txt
  )
)

echo [%date% %time%] 結束 >> run_log.txt
echo ======================================== >> run_log.txt
