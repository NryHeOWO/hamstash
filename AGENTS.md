# 项目约定（上游保留）

- 每次发生变更，都必须同步更新根目录的 `CHANGELOG.md`，用中文记录变更内容。
- 尚未发布的变更记在 `## [待发布]` 下；没有该章节时在最新版本之前新增，不擅自修改已发布版本号。

---

# Fork 自訂開發規範（feat/custom）

## Fork Changelog 規則

- 本 Fork 的所有自訂變更**只允許**記錄在根目錄的 `CHANGELOG.fork.md`（`## [待发布]` 區塊）。
- **禁止**修改上游 `CHANGELOG.md` 與上游 `.gitignore`，確保未來合併 `upstream/master` 無衝突。
- 上方「上游保留」規則僅供參考上游慣例；在 `feat/custom` 分支一律寫入 `CHANGELOG.fork.md`。

## Project Kit 交接規則

- `.agents/MEMORY.md` 必須保持 `<= 2 KB`（2,048 bytes）；歷史細節歸檔到 `.agents/sessions/YYYY-MM-DD.md`。
- `.agents/` 僅透過 `.git/info/exclude` 本地排除，不得寫入上游 `.gitignore`。

## 最小侵入與反重構規則

- 所有 Fork 自訂程式碼集中放在：
  - `server/custom/`、`server/tests/custom/`
  - `client/src/custom/`、`client/tests/custom/`
- 對上游檔案的必要修改必須加上 `# [custom]` 或 `// [custom]` 標記，且僅限最小掛鉤（hook），不得順手重構上游程式碼。
- **禁止**修改 `client/src-tauri/src/lib.rs` 中的播放追蹤邏輯。
- **禁止**在 `settings.ini` 的 `[settings]` 區段新增自訂鍵（`config_store.write_ini()` 會整段覆寫，會把未傳入的鍵洗掉）；所有自訂設定一律透過 `server/custom/config.py` 寫入獨立的 `custom_settings.json`。
- 對外 HTTP 請求必須複用 `server/services/proxy.py::make_client`。

## 建置、執行與測試指令

### 後端（`server/`）

- 啟動開發服務（**不要**用 `python main.py`）：
  - `.\venv\Scripts\python.exe run_service.py`
  - 或 `.\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 17421`
- 匯入檢查：`.\venv\Scripts\python.exe -c "import main"`（須帶隔離環境變數）
- 單元測試：`.\venv\Scripts\python.exe -m unittest discover -s tests -t . -v`（須帶隔離環境變數；`-t .` 避免 `tests/custom` 遮蔽 `server/custom`）

### 前端（`client/`）

- 安裝依賴：`npm ci`
- 驗證 esbuild：`npx esbuild --version`
- 型別檢查：`npx tsc --noEmit`
- 測試：`node --test tests/librarySync.test.mjs`

### Tauri / Rust（`client/src-tauri/`）

- 檢查編譯：`cargo check`（需先有 `backend/hamstash-server/.ci-stub` 與 `backend/nssm.exe` 佔位檔）

### 發行打包

- `scripts\build-release.ps1`（PyInstaller **只能在** `server\venv` 中執行，且打包前應清理 `server\build`）

## Windows 環境約束

- 執行 Python 前一律設定：`$env:PYTHONUTF8='1'; $env:PYTHONIOENCODING='utf-8'`。
- 產生給 PotPlayer 使用的 `.ass` 字幕必須使用 `utf-8-sig`（UTF-8 with BOM）編碼。
- **正式服務隔離**：本機 `HamStashServer` Windows 服務可能正在執行（連接埠 `17420`，資料位於 `%ProgramData%\hamstash`）。嚴禁碰觸 `%ProgramData%\hamstash` 或正式 `.anime_hub.db`；開發與測試一律透過 `SERVER_PORT`、`DATABASE_PATH`、`SETTINGS_INI_PATH`、`CUSTOM_SETTINGS_PATH` 指向暫存目錄。若開發沙盒與正式服務共用同一個 qBittorrent 實例，務必另外設定獨立 `QBIT_CATEGORY`（例如 `anime-hub-dev`），以免正式服務先掃到開發任務並標記為 `hub-unknown`。
- 檔名寫入磁碟前須進行 Windows 非法字元與保留名稱清理。
- Shell 為 Windows PowerShell 5.1（使用 `;` 而非 `&&`；注意原生指令輸出 stderr 時在 `$ErrorActionPreference='Stop'` 下的行為）。
- 檔案寫入一律採用暫存檔（`.part`）+ `os.replace` 原子替換。
- 外部 HTTP 請求一律走 `services/proxy.py::make_client`。

## GPL-3.0 與合規邊界

- 本 Fork 維持 GPL-3.0 授權，保留原 `LICENSE` 與上游署名。
- 第三方非商業素材（artwork 等）須獨立存放，並以 `CREDITS.md` 清楚標註來源與非 GPL 聲明。
- 嚴禁將任何密鑰、API key、Token 或 Cookie 提交至 git。
- 嚴禁實作 DRM 或付費牆繞過。

## 驗證證據門檻

- 非平凡的新增邏輯須附上聚焦的回歸測試。
- 宣稱完成前必須執行真實指令（測試、型別檢查、編譯檢查）並核對邊界情況與實際輸出。
