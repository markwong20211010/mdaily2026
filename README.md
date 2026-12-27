# 澳門日報每日版面閱讀器（mdaily2026）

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

## 立即執行

雙擊：

- `run_mdaily.bat`

指定日期（手動測試或補抓）：

```bat
"E:\sam\python-project\.venv\Scripts\python.exe" "E:\sam\python-project\news\mdaily2026\fetch_mdaily.py" --date 2026-12-27
```

## 每天 9 點自動更新

以系統管理員身分執行：

- `setup_schedule.bat`

排程名稱為 `MDaily2026-AutoUpdate`，每日 09:00 執行 `run_mdaily.bat`。可在「工作排程器」中調整執行帳戶、電腦喚醒或重試設定。

## 開啟網頁

驗證需要瀏覽器 Web Crypto API，因此請透過 localhost 或 HTTPS 開啟，不要以 `file://` 直接開啟。Edge/Chrome 安裝 PWA 亦請使用本機 HTTP 伺服器，例如：

```bat
cd /d E:\sam\python-project\news\mdaily2026
"E:\sam\python-project\.venv\Scripts\python.exe" -m http.server 8086
```

然後瀏覽 `http://localhost:8086/`。

> 此驗證適合個人使用的簡易門檻。由於閱讀器是靜態 PWA，驗證資訊會隨頁面提供，不能取代伺服器端帳戶驗證。

## 資料位置

- `index.html`：當次生成的網頁。
- `data/article_cache.json`：文章快取。
- `data/YYYYMMDD/img/`：指定日期的本地圖片。
- `run_log.txt`：排程執行紀錄。
- `AGENTS.md`：給 Coding Agent 使用的持久專案記憶。
- `.github/copilot-instructions.md`：VS Code Copilot 專案工作指示。
