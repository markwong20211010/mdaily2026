# 澳門日報每日版面閱讀器（mdaily2026）

線上閱讀：<https://markwong20211010.github.io/mdaily2026/>
程式碼倉庫：<https://github.com/markwong20211010/mdaily2026>

## 功能

- 使用澳門時區取得「今天」的報紙日期。
- 直接讀取 `https://www.macaodaily.com/column/YYYYMM/DD/colA01.html`。
- 從 `.macao-toc-all .macao-toc-item` 取得所有版面和新聞目錄。
- 每個版面標題使用可收合的頁面標頭，並顯示版面內新聞篇數。
- 版面標頭的「預覽」按鈕使用來源頁 `.paper-img-layout` 圖片預覽報紙版面。
- 預覽支援放大、縮小、適合視窗，以及手機雙指縮放和放大後拖曳。
- 每篇文章 footer 均附原文連結及中、英、葡三語個人閱讀版權聲明。
- 日期資料夾與文章快取只保留最近 7 個澳門日期。
- 首頁包含簡易密碼驗證，Python 產生 PBKDF2 加鹽驗證值，驗證有效期為 7 天。
- 手機內文底部中央提供「本版其他新聞」浮動按鈕，可開啟 Bottom Sheet 切換同版新聞。
- GoTop 固定於右下角，內文滾動超過 150px 才顯示；Bottom Sheet 開啟時鎖定內容滾動。
- 圖片下載失敗或快取中的圖片網址失效時，會移除破圖並顯示文字占位。
- 從內文的 `founder-content` 擷取文字與圖片。
- 桌面版為左右版面目錄與內容閱讀；手機版為卡片與全螢幕閱讀。
- 支援 PWA 安裝、離線快取和 App 圖示。
- 文章與圖片資料保存在 `data/article_cache.json`，供重複抓取復用。

## 自動更新（GitHub Actions）

- 工作流：`.github/workflows/daily-update.yml`
- 觸發：每天澳門時間 **09:00**（UTC 01:00，cron `0 1 * * *`），亦可在 Actions 頁面手動 `Run workflow`。
- 流程：`pip install -r requirements.txt` → `python fetch_mdaily.py` → 有變更則自動 commit 並 push 到 `main`。
- 推送後 GitHub Pages（`main` 分支根目錄）會自動重建網站。
- GitHub 的排程會有數分鐘延遲，實際更新時間可能在 09:00–09:20 之間。
- 密碼不寫進程式碼：工作流以 secret `MDAILY_PASSWORD` 提供，本機則讀取被忽略的 `.mdaily_password` 檔或同名環境變數。未提供密碼時，輸出頁面不含密碼閘門。

## 本機執行

環境需求：Python 3.13（本機為 `C:\Application\python\python.exe`，已安裝 `requests`、`beautifulsoup4`）。

抓取今天：

```bat
"C:\Application\python\python.exe" "C:\src\gitprojects\mdaily2026\fetch_mdaily.py"
```

指定日期（手動測試或補抓）：

```bat
"C:\Application\python\python.exe" "C:\src\gitprojects\mdaily2026\fetch_mdaily.py" --date 2026-12-27
```

雙擊 `run_mdaily.bat` 亦可：抓取完成後，若目錄是 git 倉庫，會自動 commit 並同步到 GitHub。

本機密碼檔（不進 git）：

```text
C:\src\gitprojects\mdaily2026\.mdaily_password
```

## 開啟網頁

驗證需要瀏覽器 Web Crypto API，因此請透過 localhost 或 HTTPS 開啟，不要以 `file://` 直接開啟。

```bat
cd /d C:\src\gitprojects\mdaily2026
"C:\Application\python\python.exe" -m http.server 8086
```

然後瀏覽 `http://localhost:8086/`；線上版直接開 <https://markwong20211010.github.io/mdaily2026/>。

> 此驗證適合個人使用的簡易門檻。由於閱讀器是靜態 PWA，驗證資訊會隨頁面提供，不能取代伺服器端帳戶驗證；若倉庫與 Pages 為公開狀態，網頁原始碼對任何人可見。

## Windows 排程（選用）

以系統管理員身分執行 `setup_schedule.bat` 可建立 `MDaily2026-AutoUpdate`，每日 09:00 呼叫 `run_mdaily.bat`。日常發佈已由 GitHub Actions 負責，本機排程只在想用本機網路抓取時才需要開啟。

## 在 VS Code 修改與同步

1. 以 VS Code 開啟 `C:\src\gitprojects\gitprojects.code-workspace`（或直接開 `C:\src\gitprojects`）。
2. 左側「原始檔控制」會列出 `mdaily2026` 倉庫，右上角提供 `Commit`／`Sync Changes` 按鈕。
3. 帳號憑證由 Windows 認證管理員（git credential manager）提供，推送不需要再輸入密碼；若日後憑證失效，執行一次 `git push` 會跳窗要求登入 GitHub。
4. 工作區已設定 `git.autofetch`（每 3 分鐘）、`git.confirmSync=false`、提交後自動 `sync`，可直接拉取 Actions 每日更新的提交。
5. 建議延伸模組：`GitHub Actions`（`github.vscode-github-actions`）、`Git Graph`（`mhutchie.git-graph`）。

## 資料位置

- `index.html`：當次生成的網頁。
- `data/article_cache.json`：文章快取。
- `data/YYYYMMDD/img/`：指定日期的本地圖片。
- `run_log.txt`：本機執行紀錄（不進 git）。
- `.mdaily_password`：本機密碼（不進 git）。
- `requirements.txt`：Python 依賴（供 Actions 安裝）。
- `AGENTS.md`：給 Coding Agent 使用的持久專案記憶。
- `.github/copilot-instructions.md`：VS Code Copilot 專案工作指示。
