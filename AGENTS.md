# mdaily2026 Agent Memory

## 專案目的

此目錄是澳門日報每日版面閱讀器，抓取範圍為指定日期的正式報紙版面，不是即時新聞站。

## 固定事實

- 專案根目錄：`C:\src\gitprojects\mdaily2026`
- Python 環境：`C:\Application\python\python.exe`（已安裝 requests、beautifulsoup4，見 `requirements.txt`）
- GitHub 倉庫：`https://github.com/markwong20211010/mdaily2026`（公開，main 分支由 GitHub Pages 發佈）
- 線上網址：`https://markwong20211010.github.io/mdaily2026/`
- 網站版面入口：`https://www.macaodaily.com/column/YYYYMM/DD/colA01.html`
- 澳門時區：`Asia/Macau`
- 新聞目錄來源：`.macao-toc-all .macao-toc-item`
- 內文來源：`#ozoom founder-content`
- 預設生成頁面：`index.html`
- 即時新聞參考來源：`https://www.modaily.cn`
- 正式報紙參考來源：`https://www.macaodaily.com`

## 資料與快取

- `data/article_cache.json` 是文章快取。它不是 Agent 長期記憶檔案。
- 指定日期圖片存於 `data/YYYYMMDD/img/`。
- 已抓取文章以完整文章網址作為快取鍵。
- 更新時應保留既有快取，不應只使用新抓到的文章覆蓋整份記憶。
- 圖片 404 時應從快取移除失效元素，不應保留破圖網址或讓整次抓取失敗。
- 抓取成功時以澳門日期為準，只保留最近 7 天的日期資料夾及日期可辨識的文章快取。

## 顯示與 PWA

- 桌面版使用左右版面目錄與內容閱讀模式。
- 手機版使用卡片與全螢幕對話框閱讀模式。
- `.macao-toc-item` 的版面標題使用可收合的標頭顯示，並附新聞篇數。
- 各版標頭預覽圖取自日期版面頁 `img.paper-img-layout`，以 `data-layout-id` 對應版面。
- 版面預覽需保留縮放控制與觸控 pinch/拖曳支援。
- 手機內文畫面底部中央使用「本版其他新聞」浮動按鈕開啟 Bottom Sheet 切換同版新聞。
- GoTop 固定於右下角，內文滾動超過 150px 才顯示。
- Bottom Sheet 開啟時應鎖定內容區滾動。
- 每篇文章 footer 均須保留原文連結及中、英、葡三語版權聲明，桌面與手機閱讀皆顯示。
- PWA 資源包括 `manifest.json`、`sw.js`、`icon-192.png`、`icon-512.png`、`icon-maskable-512.png`、`apple-touch-icon-180.png`。
- 圖示由 `make_icon()` 以純 Python 逐像素產生 PNG（不用 SVG、不用字型）：**紅底**（RGB 176,27,38）白色報紙版面、紅色報頭、灰色文字行。選紅色是為了與另一個即時新聞 App 的藍色圖示區分，不要改回藍色。底色必須不透明，因為 iOS 的 apple-touch-icon 會把透明底填黑；maskable 圖示要留安全區（`inset=0.13`）。
- 手機安裝：Chromium 用 `beforeinstallprompt` 顯示「安裝 App」按鈕；iOS 沒有該事件，改用 UA 偵測顯示同一按鈕並開啟安裝說明 dialog（`installHelpDialog`）。已安裝（standalone）時不得顯示該按鈕。
- PWA 檔案應透過 HTTP 伺服器提供，不建議把 Service Worker 相對於 `file://` 直接期待正常運作。改動快取清單時要同步提升 `sw.js` 的 `CACHE` 版本號。
- 驗證頁面的 PBKDF2 salt/hash 由 Python 產生；不要把密碼明文寫進輸出 HTML 或 JavaScript。簡易靜態驗證不是伺服器端安全邊界。

## 排程

- 主要排程：GitHub Actions `.github/workflows/daily-update.yml`，每天澳門時間 09:00（UTC cron `0 1 * * *`）抓取、commit 並 push 到 `main`，觸發 Pages 重建。
- 密碼驗證用 `auth.json` 內的固定 salt 與 PBKDF2-HMAC-SHA256 雜湊（310000 次）比對，檔案內沒有明文密碼與備註欄位；Actions 與本機產生頁面都只需讀這個檔，不需要任何 secret。
- `fetch_mdaily.py` 只讀取 `auth.json`，不產生任何雜湊；產生或更換雜湊的工具是本機專用 `make_auth.py`，已列入 `.gitignore`，不得提交。
- 改密碼：在本機執行 `python make_auth.py`（互動輸入，或 `make_auth.py "新密碼"`、環境變數 `MDAILY_PASSWORD`），會重寫 `auth.json`，之後提交即可。
- 本機批次檔：`run_mdaily.bat`（抓取後若為 git 倉庫會自動 commit 並同步）；`setup_schedule.bat` 為選用的 Windows 工作排程，名稱 `MDaily2026-AutoUpdate`，每天 09:00。
- 執行紀錄：`run_log.txt`（不進 git）

## 文件分工

- GitHub 上的 `README.md` 只放中、英、葡三語版權聲明，不得改回開發說明。
- 開發記錄寫在本機 `DEVNOTES.md`，已列入 `.gitignore`，不提交。
- `AGENTS.md` 與 `.github/copilot-instructions.md` 仍會提交，供 Agent 與 Copilot 使用。

## 常用指令

抓取今天：

```bat
"C:\Application\python\python.exe" "C:\src\gitprojects\mdaily2026\fetch_mdaily.py"
```

補抓指定日期：

```bat
"C:\Application\python\python.exe" "C:\src\gitprojects\mdaily2026\fetch_mdaily.py" --date 2026-12-27
```

本機驗證：

```bat
cd /d C:\src\gitprojects\mdaily2026
"C:\Application\python\python.exe" -m http.server 8086
```

## 修改規則

- 修改抓取程式時，先用指定日期進行復現，再執行預設今天抓取。
- 修改 HTML/PWA 時，優先保留既有版面目錄、桌面版、手機版和離線快取行為。
- 不得把 `data/article_cache.json`、圖片或執行日誌提交為人工密鑰或敏感資料。
- 修改抓取 selectors 前，先實際檢查網站回傳 HTML；不得只依內容猜測。

## AI 摘要（內容摘要按鈕）

- 摘要一律在「抓取階段」產生（本機或 GitHub Actions），瀏覽器不呼叫任何模型、不持有金鑰；`copilot-sdk` 屬 Node/Python 端 SDK，不可放入這個靜態站。
- `summarize_mdaily.py` 讀 `data/article_cache.json`、呼叫 OpenAI 兼容 `chat/completions`、寫 `data/summaries.json`；金鑰只經環境變數或 repo secret `MDAILY_LLM_TOKEN` 傳入。
- 沒有摘要時 `<body data-summary="0">`，兩個按鈕保持隱藏；有摘要才顯示，內容由 `fetch_mdaily.py` 寫入每篇文章的 `.article-summary`。
- 按鈕位置不可隨意改：desktop `#summaryBtn` 固定 `left:356px`（側欄 340 + 16，即內容容器左下角）；mobile `#summaryBtnMobile` 放在文章 dialog 的 `.floating-actions` 內 `left:16px`（螢幕左下角）。
## 手機版「本版其他新聞」bottom sheet

- 由 `#openEditionSheet` 開啟：`backdrop.classList.add('open')` 後全靠 CSS 過渡，不再切換 `display`。
- 過渡參數不可亂改：`.sheet-backdrop` 用 `opacity .3s` + `visibility 0s linear .3s`（關閉時延遲隱藏），`.bottom-sheet` 用 `transform .3s cubic-bezier(.32,.72,0,1)`，關閉態 `translateY(100%)`、`.open` 時 `translateY(0)`。
- `.sheet-handle` 與 `.sheet-header` 為拖曳區（`touch-action:none`，各自 `pointerdown/move/up/cancel`）；拖動時 inline `transition:none` + `translateY(delta)` 跟手，放手時 `delta > 高度 25%` 或 `delta > 48px 且速度 > 0.5px/ms` 即關閉，否則彈回。
- 拖曳區內的 `button`（如關閉 ×）不觸發拖曳；`.sheet-handle::before` 縱向擴大可點範圍，不需改 markup。
### 標題吸頂與「下一版」

- `.sheet-top`（包住 `.sheet-handle` + `.sheet-header`）是唯一 sticky 容器，`position:sticky; top:0; z-index:3; background:white`；`.bottom-sheet` 的 `padding` 改為 `0 12px …`，上下留白改由 `.sheet-top` 的 `padding-top` 與 `.sheet-list` 的 `padding` 提供，否則 sticky 會出現縫。
- 拖曳區由 `[sheetHandle, sheetHeader]` 改為 `[sheetHandle, sheetTop]`，`sheet-top` 要保留 `touch-action:none`。
- 「下一版」按鈕由 `renderSheet()` 在每次重建列表時追加到 `.sheet-list` 最後，文字取自 `editionQuickData[index+1].title` 與篇數；點擊後切換 `card.dataset.target` 到該版第一篇、`showMobileArticle()`、`renderSheet(index+1)`、`sheetPanel.scrollTop=0`，**sheet 保持打開**（可繼續挑文章）。最後一版（C05）不顯示該按鈕。
### 修正與手勢

- 修 bug：`openEditionSheet()` 原本用 `renderSheet(editionIndex)`（進入 dialog 時的卡片版面），所以「下一版」跳到 A02、選完文章再開 sheet 會被打回 A01。現在改為 `renderSheet(currentEdition)`，`currentEdition` 由 `renderSheet()` 更新，同一篇閱讀期間記住最後看過的版面。
- 左滑返回：dialog 上以 `pointerdown/pointerup` 偵測 `pointerType` 為 `touch`/`pen` 的水平左滑（`deltaX < -70`、水平位移 > 垂直 1.6 倍、900ms 內）；sheet 開著時左滑先關 sheet，否則呼叫 `closeArticleDialog()`（與 ← 返回 一致）。dialog 加 `touch-action:pan-y`，避免橫向手勢被原生滾動取消。滑鼠拖曳不會觸發。
### 左滑返回（已改為 touch 事件 + 跟手動畫，取代上段 pointer 寫法）

- 改用 `touchstart/touchmove/touchend`（`pointerup` 在真機上常因原生滾動被 `pointercancel` 吃掉，這是以往「左滑沒效果」的原因）；`touchmove` 用 `{passive:false}`，判定為橫向後才 `preventDefault()`。
- 判定：單指、`|deltaX| > 12` 起判、`|deltaX| > |deltaY| * 1.2` 才進入滑動模式；縱向為主的滑動直接放棄且不位移，避免干擾閱讀滾動。
- 跟手回饋：`dialog.style.transform = translateX(deltaX)`（右滑橡筋上限 28px），放手時 `deltaX < -90` 或速度 `< -0.5px/ms` → `translateX(-100%)` 並在 210ms 後 `close()`；否則 `translateX(0)` 彈回。
- sheet 開著時不觸發（交給 sheet 自己的拖曳與關閉）。
- 動畫時間常數：離開 `.22s ease-out`、彈回 `.24s cubic-bezier(.32,.72,0,1)`。
### 文章圖片（重要）

- 圖片**不可**存本機 `data/*/img`：原寫法用 `urljoin("https://www.macaodaily.com", "../../../pic/...")` 會得到 `/pic/...` 並 404，圖片會被靜默丟棄（歷史上頁面因此 0 張正文圖）。
- 正確圖床：`https://nginx-amrb.modaily.cn/amrb/epaper/pic/YYYYMM/DD/<檔名>`，實測無防盜鏈。由 `resolve_image_url()` 統一轉換，元素 `src` 直接存絕對網址。
- 不要為了離線而把圖片下載進 repo：一天 40 版數百張、每張 200–400KB，git 歷史會爆。離線靠 service worker 首次瀏覽時快取。
- `CACHE_SCHEMA` 升版代表文章快取要整批重解析，改動圖片欄位時要一起加。