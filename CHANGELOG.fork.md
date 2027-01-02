# Fork 變更日誌（feat/custom）

本檔案僅記錄 `feat/custom` 分支的 Fork 自訂變更；上游 `CHANGELOG.md` 保持原樣以減少合併衝突。

## [待发布]

### 新增
- **MKV 多內封字幕軌清單、語言偏好與手動指定抽取**（`server/custom/config.py`、`routers/custom_settings.py`、`services/danmaku_ass.py`、`routers/danmaku.py`、`client/src/custom/components/DanmakuDialog.tsx`、`BatchDanmakuDialog.tsx`、`CustomSettingsSection.tsx`）：
  - `GET /custom/danmaku/existing-subs` 新增回傳完整 `embedded_tracks` 陣列（含 `stream_index`、`codec`、`language`、`title`、`is_default`、`supported`、`unsupported_reason` 與 `script_variant`），並支援以 `preferred_sub_lang`（`cht` 繁體優先為預設／`chs` 簡體優先／`default` 依檔案預設軌）評分挑選；`pick_best_chinese_sub_track()` 讓繁體文字軌權重高於僅標記 `is_default=True` 的簡體軌（修正 LoliHouse 簡繁雙軌自動選中繁體軌），並以執行緒安全的短快取加速切換。
  - `POST /custom/danmaku/download` 支援 `embedded_track_index` 明確指定抽取的 MKV 軌道（不被自動評分或外掛 `.ass` 覆蓋），`POST /custom/danmaku/batch-status` 亦回傳各集 `embedded_best_track`。
  - 單集彈窗「合併來源字幕」改為可選 `<select>` 下拉清單（並列外掛 `.ass` 與全部 MKV 內封軌，圖形字幕標示停用原因）；批量彈窗與「設定 → Fork 擴展」新增「內封字幕合併偏好」切換，每集列即時顯示將採用的軌道徽章（如 `內封 軌#3 繁體`）。
- **彈幕防重疊排版引擎升級與共用細緻樣式面板**（`server/custom/config.py`、`routers/custom_settings.py`、`services/danmaku_types.py`、`services/danmaku_ass.py`、`routers/danmaku.py`、`client/src/custom/danmakuStyle.ts`、`components/DanmakuStylePanel.tsx`）：
  - 擴充 19 項彈幕樣式與過濾設定（`font_name`、`bold`、`font_size`、`outline`、`shadow`、`opacity`、`scroll_duration`、`fixed_duration`、`screen_area`、`line_height_scale`、`horizontal_gap`、`margin_top`、`density_percent`、`overflow_mode`、`top_mode`、`bottom_mode`、`allow_color`、`dedup_window_sec`、`blocked_keywords`），並完整向下相容舊版 `custom_settings.json` 與 `max_density_per_sec`。
  - 強化 `estimate_text_width`（以 `unicodedata.east_asian_width` 區分漢字／假名／全形／Emoji／半形，含粗體、描邊與 1.12 安全係數）、滾動進場間距＋防追尾、固定頂底獨立軌道與 `overflow_mode="drop"` 零重疊丟棄、2 秒視窗確定性抽稀、刷屏去重與關鍵字屏蔽。
  - 新增共用元件 `DanmakuStylePanel`（即時預覽橫幅、3 組一鍵預設「清爽追番／標準模式／極簡低干擾」、常用字體快選、滑桿與關鍵字標籤管理、儲存為全域預設），於 `DanmakuDialog`、`BatchDanmakuDialog` 與 `CustomSettingsSection` 三處複用。
- **基礎架構與獨立自訂設定**：
  - 初始化 Fork 開發規範（`AGENTS.md`）與獨立變更日誌（`CHANGELOG.fork.md`）。
  - 新增獨立自訂設定模組 `server/custom/config.py`（使用 `custom_settings.json` 原子讀寫，避免被 `settings.ini` 的 `write_ini` 覆寫），支援 `CUSTOM_SETTINGS_PATH` 環境變數覆寫。
  - 新增 `GET/PUT /custom/settings`（敏感欄位遮罩與 `clear_*` 清除旗標），並於設定頁新增獨立「Fork 擴展」分類（`client/src/custom/components/CustomSettingsSection.tsx`）管理 TMDB Key、Changelog URL、Bilibili Cookie 與彈幕預設樣式，完全不觸動原版 `settings.ini`。
  - 新增 `server/custom/__init__.py`（`register_custom_routers`）與前端共用輔助模組 `client/src/custom/api.ts`。
- **首頁概覽統計儀表板（唯讀）**：
  - 新增唯讀統計服務與路由 `GET /custom/dashboard/summary`（零寫入、零磁碟掃描），彙整媒體庫總覽、觀看狀態分布、近 30 天每日觀看趨勢與連續觀看天數、繼續觀看、最近觀看、熱門類型／動畫公司／分級分布與近 7 天 RSS 命中健康狀態。
  - 新增側邊欄「概覽」分頁、`DashboardPage` 與無外部圖表依賴的 SVG 圖表元件 `DashboardCharts`，並支援在「預設首頁」選擇「概覽統計」。
- **主題系統與 GPT娘 主題**：
  - 新增主題註冊表（`client/src/custom/themes/registry.ts`），完整保留原版深色／淺色並新增 `GPT娘 · 白龍`（`gpt-chan`）與 `GPT娘 · 黑龍`（`gpt-chan-dark`）兩套配色。
  - 新增 `ThemeSelector`（整合於設定頁「外觀」區塊）與 `GptChanBackdropAndMascot`（掛載於 `App.tsx`，僅於 GPT娘 主題啟用時呈現可控透明度背景壁紙與可收合／點擊切換動作的右下角 Q 版看板娘；原版深淺色零視覺變更）。
  - 於 `client/public/custom-themes/gpt-chan/CREDITS.md` 完整署名 ZipZipPipe、CrossPet（`lokicorvus`, CC BY-NC-SA 4.0）與 GPT-Niang，並註明非 GPL-3.0 授權邊界。
- **擴充資源站與多站合併搜尋**：
  - 新增蜜柑計畫（`mikan`）與 ACG.RIP（`acgrip`）兩個資源站適配器，自動註冊至 `/resources/sources`（與原有 `dmhy`、`animegarden`、`nyaa` 並存）。
  - 新增並發多站搜尋服務與路由 `GET /custom/resources/search-multi`，支援跨站 `btih`（含 40 位十六進位與 32 位 Base32）去重、`also_in` 來源標記、單站超時／錯誤容錯與冷卻時間控制。
  - 於下載頁整合 `MultiSourceBar`（單站／多站合併切換、來源勾選、狀態徽章與多站模式下保護 RSS 訂閱規則建立）。
- **Bilibili / 巴哈姆特動畫瘋 彈幕抓取與非破壞性 ASS 合併**：
  - 新增 Bilibili（Protobuf `seg.so` 純 Python 解碼並自動回退 XML）與巴哈姆特動畫瘋彈幕抓取服務，以及標準 `.ass` 排版生成器（防重疊軌道、時間偏移、密度上限、UTF-8 BOM 原子寫入）。
  - 新增**非破壞性**對話字幕合併功能：自動偵測原字幕編碼與 `PlayRes`，保留原對話字幕完全不動，另存為 `{video_stem}.danmaku-merged.ass`（對話層 `Layer >= 10` 置頂、彈幕層 `Layer 0` 置底）。
  - 新增 `POST /custom/danmaku/search`、`GET /custom/danmaku/episodes`、`GET /custom/danmaku/existing-subs`、`POST /custom/danmaku/download` 與 `DanmakuDialog`，於影視庫詳情分集列新增「抓取彈幕」按鈕。
- **AnimeThemes.moe OP/ED 歌名與歌手查詢（純顯示精簡版）**：
  - 保留唯讀 `GET /custom/animethemes/lookup` 與 `animethemes_client.py`（沿用 `id_mapping_cache` / `arm_client` 經 MAL → AniList → AniDB → 標題降級查詢，含 10 分鐘 TTL 快取），僅整理 `label`（OP1/ED1）、`song_title`、`artists` 與 `episodes`。
  - 移除影音下載器（`animethemes_downloader.py`）、本地下載／播放／刪除端點，並還原 `server/routers/library.py` 的 `Themes/` 跳過接點以進一步縮小上游差異。
  - 精簡 `ThemesDrawer` 為純 OP/ED 分組清單，每列提供一鍵複製「歌名 - 歌手名」按鈕，且不因背景遮罩拖曳誤關。

### 修復
- **蜜柑計畫（Mikan）搜尋結果解析相容新版 `yz-table` 版面**（`server/custom/sources/mikan.py`）：
  - 蜜柑計畫改版後將搜尋結果頁從舊版 `table.table` / `tr.js-search-results-row` / `a.magnet-link-wrap` 改為 `table.yz-table` / `tr.js-episode` / `a.yz-table__name` / `button.js-magnet` / `.yz-table__size` / `.yz-table__time`，導致舊選擇器回傳 0 筆。
  - 同步支援新版 `yz-table`（並忽略行動端重複的 `li.yz-mres`）、`data-magnet` / `data-episode-hash` / `.torrent` 40-hex 磁力回退與舊版鏡像站 DOM；補齊對應回歸單元測試。
- **多季番劇「繼續觀看」下一集定位錯誤**（`server/custom/services/dashboard_stats.py`、`client/src/custom/jumpTarget.ts`、`DashboardPage.tsx`、`LibraryPage.tsx`、`LibraryDetailView.tsx`）：
  - 改以升序季別與集數（`Season 01` < `Season 02` < …，作品名桶／劇場版／OVA 次之，`Season 00` / `Specials` / `Others` 最後）並從最新觀看紀錄（`watched_at`）往後尋找第一個未看正片集數，跨季接續 `S01E12 → S02E01`，之後全已看時才退回最早未看正片集數；同時回傳 `next_episode_rel_path`。
  - 前端詳情頁跳轉改以 `rel_path` 與 `season + filename` 精準定位高亮（不再以裸 `filename` 誤中上方其他季別），並新增前後端多季回歸測試。
- **AnimeThemes 503 容錯與 Jikan v4／MyAnimeList 自動備援**（`server/custom/services/animethemes_client.py`、`themes_download.py`、`ThemesDrawer.tsx`）：
  - AnimeThemes.moe 回傳 `429`/`502`/`503` 時執行有限次數短退避重試並立即熔斷，自動備援改查 `Jikan API v4`（`/v4/anime/{mal_id}/themes` 與 `/v4/anime?q=...`）；若 Jikan 連線逾時則再自動備援直連 MyAnimeList（`/anime/{mal_id}` 與 `/search/prefix.json`）。
  - 新增 `parse_mal_theme_string()` 解析編號、`feat.`、括號日文原名、`(CV: ...)` 與 `(eps ...)` 集數。
  - 所有資料源皆失敗時拋出明確 `AnimeThemesError`，前端顯示真實錯誤訊息與重試按鈕（不再靜默顯示找不到資料），並於頁尾動態標示實際命中的資料來源（AnimeThemes.moe／Jikan／MyAnimeList）。
- **彈幕搜尋、記憶對應、批量下載與 MKV 內封字幕合併**（`server/custom/`、`client/src/custom/`）：
  - 新增 `danmaku_titles.py`，以 `TMDB (zh-TW)` → `Bangumi infobox 別名（台灣／繁體優先）` → `簡轉繁` 順序解析台灣正式譯名（附記憶體快取與副標題精簡關鍵字，保留 `Re:` 等短前綴），於 `DanmakuDialog` 巴哈分頁自動預填並提供一鍵候選譯名標籤。
  - 新增 `danmaku_mappings.py`（獨立 `danmaku_mappings.json` 原子讀寫），依番劇 `bgm_id + season` 記憶上次選用的 B 站／巴哈作品，開啟同番其他集或批量視窗時自動帶出。
  - 新增 `GET /custom/danmaku/context`、`POST /custom/danmaku/batch-status` 與 `BatchDanmakuDialog`（「批量彈幕」按鈕），支援 1 對 1 自動配對、跳過已有彈幕、0.75s 禮貌間隔順序下載、即時進度條、中止與失敗重試。
  - `danmaku_ass.py` 新增 MKV 內封中文字幕（ASS/SRT）探測與自動抽取合併（優先使用 `ffmpeg`/`ffprobe`，備援 `mkvextract`/`mkvmerge`）；若工具缺失或僅含圖形字幕，自動退回獨立 `.danmaku.ass` 並明確提示。
  - 移除 `DanmakuDialog` 與 `BatchDanmakuDialog` 背景遮罩點擊關閉與拖曳誤關行為，改為僅由關閉按鈕或下載全部成功時關閉並顯示提示。
- **整理輪詢與沙盒隔離**（`qbittorrent_client.py`、`services/organize.py`、`routers/setup.py`、`routers/download_tasks.py`、`DownloadManagerPage.tsx`）：
  - 新增 `QBIT_CATEGORY` 環境變數支援（預設仍為 `anime-hub`），避免開發沙盒與正式 `HamStashServer` 共用同一 qBittorrent 時互搶任務並誤標 `hub-unknown`。
  - 首次引導完成儲存 qBittorrent 連線（`POST /setup/qbittorrent/apply`）後立即喚醒 `organize_loop()`，不必死等預設 300 秒輪詢間隔。
  - 補齊 `[ORGANIZE]` 關鍵日誌（跳過 `hub-unknown` 去重提示、`moving/error/missingFiles` 暫緩提示、開始與整理完成紀錄）。
  - 下載詳情頁將 `hub-unknown` 標籤明確映射為「未識別」，不再誤顯示為「已完成」。
- **GPT娘 主題壁紙頂部遮擋**（`gpt-chan/theme.css`、`GptChanBackdropAndMascot.tsx`）：
  - 嚴格限定於 `[data-theme="gpt-chan"]` 與 `[data-theme="gpt-chan-dark"]` 作用域內，將各分頁靜態頂部標題列改為透明＋柔和漸層淡出（移除模糊橫線，保留影視庫詳情頁頭圖橫幅），並調降側邊欄、表格 `thead`、sticky 工具列與內容／空狀態卡片背景不透明度（彈窗維持高不透明度以利閱讀），原版深／淺色零殘留。
  - 壁紙容器鎖定 `h-screen w-screen` 並明定 `objectPosition: "center top"`，確保人物額頭以上不再被裁切或遮擋。
- **巴哈姆特動畫瘋彈幕搜尋與分集解析**（`server/custom/services/danmaku_bahamut.py`）：
  - 搜尋 HTML 解析嚴格限定於 `.animate-theme-list .theme-list-block` 內的 `a.theme-list-main`，移除全頁掃描回退，無結果時回傳空陣列，不再誤抓廣告／推薦番。
  - 新增無額外依賴的簡體轉繁體（Windows 使用原生 `LCMapStringEx`，跨平台回退內建映射表）並於無結果時嘗試去空格重搜。
  - 區分 `animeRef.php`（`ref:{sn}`）與 `animeVideo.php` 編號，載入分集時對 `ref:` 正確請求 `animeRef.php?sn=...` 並跟隨重定向；若回傳系統訊息／地區限制／年齡驗證頁則拋出明確錯誤訊息，不再將網頁 `<title>` 偽造為第 1 集。
- **`GET /bangumi/schedule` 並發寫入 500**（`services/anime_origin_cache.py`）：
  - 改用 SQLite `on_conflict_do_update` upsert 寫入 `anime_origin_cache`，避免開發模式雙請求同時查空快取時觸發 `UNIQUE constraint failed: anime_origin_cache.bgm_id`。

### 變更
- `server/services/changelog.py`：預設 `CHANGELOG_URL` 指向 Fork 的 `CHANGELOG.fork.md`，並新增 `_resolve_changelog_url()`（優先序：`HAMSTASH_CHANGELOG_URL` 環境變數 → `custom_settings.json` 的 `changelog_url` → 預設 URL）。
- `server/tmdb_client.py`：保留模組層級 `TMDB_API_KEY` 相容性，新增 `get_tmdb_api_key()`（優先序：`TMDB_API_KEY` 環境變數 → `custom_settings.json` 的 `tmdb_api_key` → 模組預設值）。
- `client/src-tauri/tauri.conf.json`：將 `plugins.updater.endpoints` 更新為 Fork release URL，並暫時設定 `bundle.createUpdaterArtifacts` 為 `false` 供未簽章開發測試使用。
