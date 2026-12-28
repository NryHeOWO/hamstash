import { useEffect, useState } from "react";
import { CheckCircle2, KeyRound, Loader2, MessageSquareText, RotateCcw, Save, Trash2 } from "lucide-react";
import {
  getCustomSettings,
  updateCustomSettings,
  type CustomSettings,
  type CustomSettingsPatch,
} from "../api";

const DEFAULT_FORK_CHANGELOG_URL =
  "https://raw.githubusercontent.com/NryHeOWO/hamstash/feat/custom/CHANGELOG.fork.md";

function clampNumber(value: number, min: number, max: number, fallback: number): number {
  if (!Number.isFinite(value)) return fallback;
  return Math.min(max, Math.max(min, value));
}

export function CustomSettingsSection() {
  const [loaded, setLoaded] = useState<CustomSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [clearingField, setClearingField] = useState<"tmdb" | "bilibili" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const [tmdbApiKeyInput, setTmdbApiKeyInput] = useState("");
  const [changelogUrl, setChangelogUrl] = useState("");
  const [bilibiliCookieInput, setBilibiliCookieInput] = useState("");
  const [danmakuFont, setDanmakuFont] = useState("Microsoft YaHei");
  const [danmakuFontSize, setDanmakuFontSize] = useState(36);
  const [danmakuOpacity, setDanmakuOpacity] = useState(0.8);
  const [danmakuArea, setDanmakuArea] = useState(0.75);
  const [danmakuSpeedSec, setDanmakuSpeedSec] = useState(10);
  const [danmakuMaxDensity, setDanmakuMaxDensity] = useState(0);

  const applyServerState = (cfg: CustomSettings) => {
    setLoaded(cfg);
    setChangelogUrl(cfg.changelog_url);
    setDanmakuFont(cfg.danmaku_font);
    setDanmakuFontSize(cfg.danmaku_font_size);
    setDanmakuOpacity(cfg.danmaku_opacity);
    setDanmakuArea(cfg.danmaku_area);
    setDanmakuSpeedSec(cfg.danmaku_speed_sec);
    setDanmakuMaxDensity(cfg.danmaku_max_density);
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    getCustomSettings()
      .then((cfg) => {
        if (active) applyServerState(cfg);
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "無法載入 Fork 自訂設定");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const patch: CustomSettingsPatch = {
        changelog_url: changelogUrl.trim(),
        danmaku_font: danmakuFont.trim() || "Microsoft YaHei",
        danmaku_font_size: Math.round(clampNumber(danmakuFontSize, 12, 120, 36)),
        danmaku_opacity: Number(clampNumber(danmakuOpacity, 0.05, 1.0, 0.8).toFixed(2)),
        danmaku_area: Number(clampNumber(danmakuArea, 0.1, 1.0, 0.75).toFixed(2)),
        danmaku_speed_sec: Number(clampNumber(danmakuSpeedSec, 2.0, 30.0, 10.0).toFixed(1)),
        danmaku_max_density: Math.round(clampNumber(danmakuMaxDensity, 0, 200, 0)),
      };
      if (tmdbApiKeyInput.trim()) {
        patch.tmdb_api_key = tmdbApiKeyInput.trim();
      }
      if (bilibiliCookieInput.trim()) {
        patch.bilibili_cookie = bilibiliCookieInput.trim();
      }
      const updated = await updateCustomSettings(patch);
      applyServerState(updated);
      setTmdbApiKeyInput("");
      setBilibiliCookieInput("");
      setMessage("已獨立儲存至 custom_settings.json（不影響原版 settings.ini）");
    } catch (err) {
      setError(err instanceof Error ? err.message : "儲存 Fork 自訂設定失敗");
    } finally {
      setSaving(false);
    }
  };

  const handleClearSecret = async (which: "tmdb" | "bilibili") => {
    setClearingField(which);
    setError(null);
    setMessage(null);
    try {
      const updated = await updateCustomSettings(
        which === "tmdb"
          ? { clear_tmdb_api_key: true }
          : { clear_bilibili_cookie: true },
      );
      applyServerState(updated);
      if (which === "tmdb") {
        setTmdbApiKeyInput("");
        setMessage("已清除自訂 TMDB API Key（將退回環境變數或內建預設）");
      } else {
        setBilibiliCookieInput("");
        setMessage("已清除 Bilibili Cookie");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "清除設定失敗");
    } finally {
      setClearingField(null);
    }
  };

  const handleResetDanmakuDefaults = () => {
    setDanmakuFont("Microsoft YaHei");
    setDanmakuFontSize(36);
    setDanmakuOpacity(0.8);
    setDanmakuArea(0.75);
    setDanmakuSpeedSec(10);
    setDanmakuMaxDensity(0);
    setMessage("已重設為彈幕預設值，請點擊「儲存自訂設定」套用");
  };

  const busy = loading || saving || clearingField !== null;

  return (
    <div className="space-y-6">
      <div className="rounded-md border border-border bg-surface p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-sm">
              <KeyRound size={14} className="text-vermillion" />
              <span>Fork 自訂金鑰與更新來源</span>
            </div>
            <p className="mt-1 font-mono text-[11px] text-muted">
              此分頁設定獨立寫入 <span className="text-paper">custom_settings.json</span>，與上方「應用」及原版{" "}
              <span className="text-paper">settings.ini</span> 完全隔離。
            </p>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleSave()}
            className="inline-flex items-center gap-1.5 rounded-md border border-vermillion px-3 py-1.5 font-mono text-xs text-vermillion transition-colors hover:bg-vermillion hover:text-ink disabled:opacity-40"
          >
            {saving ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />}
            {saving ? "儲存中..." : "儲存自訂設定"}
          </button>
        </div>

        {loading && (
          <div className="mt-3 flex items-center gap-2 font-mono text-[11px] text-muted">
            <Loader2 size={13} className="animate-spin" />
            正在讀取自訂設定...
          </div>
        )}

        {error && <p className="mt-3 font-mono text-[11px] text-vermillion">{error}</p>}
        {message && (
          <p className="mt-3 flex items-center gap-1.5 font-mono text-[11px] text-gold">
            <CheckCircle2 size={13} />
            {message}
          </p>
        )}

        <div className="mt-4 space-y-4">
          {/* TMDB API Key */}
          <div className="rounded border border-border bg-ink/40 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="custom-tmdb-key" className="text-xs font-medium text-paper">
                TMDB API Key 覆寫
              </label>
              <div className="flex items-center gap-2 font-mono text-[11px]">
                <span className={loaded?.has_tmdb_api_key ? "text-gold" : "text-muted"}>
                  {loaded?.has_tmdb_api_key
                    ? `已設定（${loaded.tmdb_api_key_preview}）`
                    : "未設定（使用環境變數或內建值）"}
                </span>
                {loaded?.has_tmdb_api_key && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleClearSecret("tmdb")}
                    className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[10px] text-muted transition-colors hover:border-vermillion hover:text-vermillion disabled:opacity-40"
                  >
                    {clearingField === "tmdb" ? (
                      <Loader2 size={11} className="animate-spin" />
                    ) : (
                      <Trash2 size={11} />
                    )}
                    清除
                  </button>
                )}
              </div>
            </div>
            <p className="mt-1 font-mono text-[11px] text-muted">
              輸入新金鑰後儲存可覆寫預設 TMDB Key；留空不影響現有已儲存金鑰。
            </p>
            <input
              id="custom-tmdb-key"
              type="password"
              autoComplete="off"
              value={tmdbApiKeyInput}
              disabled={busy}
              onChange={(e) => setTmdbApiKeyInput(e.target.value)}
              placeholder={
                loaded?.has_tmdb_api_key
                  ? "輸入新的 TMDB API Key 以替換（留空保持現狀）"
                  : "貼上 TMDB v3 API Key"
              }
              className="mt-2 w-full rounded border border-border bg-ink px-3 py-1.5 font-mono text-xs text-paper outline-none placeholder:text-muted/60 focus:border-vermillion"
            />
          </div>

          {/* Changelog URL */}
          <div className="rounded border border-border bg-ink/40 p-3">
            <label htmlFor="custom-changelog-url" className="text-xs font-medium text-paper">
              更新日誌 URL 覆寫（Changelog）
            </label>
            <p className="mt-1 font-mono text-[11px] text-muted">
              留空將使用 Fork 預設的 CHANGELOG.fork.md；若有設定環境變數 HAMSTASH_CHANGELOG_URL 則以環境變數優先。
            </p>
            <input
              id="custom-changelog-url"
              type="url"
              value={changelogUrl}
              disabled={busy}
              onChange={(e) => setChangelogUrl(e.target.value)}
              placeholder={DEFAULT_FORK_CHANGELOG_URL}
              className="mt-2 w-full rounded border border-border bg-ink px-3 py-1.5 font-mono text-xs text-paper outline-none placeholder:text-muted/60 focus:border-vermillion"
            />
          </div>

          {/* Bilibili Cookie */}
          <div className="rounded border border-border bg-ink/40 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="custom-bili-cookie" className="text-xs font-medium text-paper">
                Bilibili Cookie（選填，僅用於彈幕搜尋與抓取）
              </label>
              <div className="flex items-center gap-2 font-mono text-[11px]">
                <span className={loaded?.has_bilibili_cookie ? "text-gold" : "text-muted"}>
                  {loaded?.has_bilibili_cookie
                    ? `已設定（${loaded.bilibili_cookie_preview}）`
                    : "未設定"}
                </span>
                {loaded?.has_bilibili_cookie && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleClearSecret("bilibili")}
                    className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[10px] text-muted transition-colors hover:border-vermillion hover:text-vermillion disabled:opacity-40"
                  >
                    {clearingField === "bilibili" ? (
                      <Loader2 size={11} className="animate-spin" />
                    ) : (
                      <Trash2 size={11} />
                    )}
                    清除
                  </button>
                )}
              </div>
            </div>
            <p className="mt-1 font-mono text-[11px] text-muted">
              僅在本機儲存，不回傳明文。若 Bilibili 關鍵字搜尋遇到 -412 風控可在此填入瀏覽器 Cookie（例如 SESSDATA=...; buvid3=...）。
            </p>
            <input
              id="custom-bili-cookie"
              type="password"
              autoComplete="off"
              value={bilibiliCookieInput}
              disabled={busy}
              onChange={(e) => setBilibiliCookieInput(e.target.value)}
              placeholder={
                loaded?.has_bilibili_cookie
                  ? "輸入新的 Cookie 以替換（留空保持現狀）"
                  : "SESSDATA=...; buvid3=..."
              }
              className="mt-2 w-full rounded border border-border bg-ink px-3 py-1.5 font-mono text-xs text-paper outline-none placeholder:text-muted/60 focus:border-vermillion"
            />
          </div>
        </div>
      </div>

      {/* Danmaku defaults */}
      <div className="rounded-md border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2 text-sm">
              <MessageSquareText size={14} className="text-vermillion" />
              <span>彈幕 ASS 預設樣式</span>
            </div>
            <p className="mt-1 font-mono text-[11px] text-muted">
              在影視庫開啟「抓取彈幕」視窗時自動帶入的預設樣式參數。
            </p>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={handleResetDanmakuDefaults}
            className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 font-mono text-[11px] text-muted transition-colors hover:border-vermillion hover:text-vermillion disabled:opacity-40"
          >
            <RotateCcw size={12} />
            恢復預設值
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <label className="flex flex-col gap-1 font-mono text-xs text-muted">
            <span>預設字體</span>
            <input
              type="text"
              value={danmakuFont}
              disabled={busy}
              onChange={(e) => setDanmakuFont(e.target.value)}
              placeholder="Microsoft YaHei"
              className="rounded border border-border bg-ink px-2.5 py-1.5 text-xs text-paper outline-none focus:border-vermillion"
            />
          </label>

          <label className="flex flex-col gap-1 font-mono text-xs text-muted">
            <span>預設字號（12~120px）</span>
            <input
              type="number"
              min={12}
              max={120}
              step={1}
              value={danmakuFontSize}
              disabled={busy}
              onChange={(e) =>
                setDanmakuFontSize(clampNumber(Number(e.target.value), 12, 120, 36))
              }
              className="rounded border border-border bg-ink px-2.5 py-1.5 text-xs text-paper outline-none focus:border-vermillion"
            />
          </label>

          <label className="flex flex-col gap-1 font-mono text-xs text-muted">
            <span>滾動時間（2~30 秒）</span>
            <input
              type="number"
              min={2}
              max={30}
              step={0.5}
              value={danmakuSpeedSec}
              disabled={busy}
              onChange={(e) =>
                setDanmakuSpeedSec(clampNumber(Number(e.target.value), 2, 30, 10))
              }
              className="rounded border border-border bg-ink px-2.5 py-1.5 text-xs text-paper outline-none focus:border-vermillion"
            />
          </label>

          <label className="flex flex-col gap-1 font-mono text-xs text-muted">
            <span>不透明度（{Math.round(danmakuOpacity * 100)}%）</span>
            <input
              type="range"
              min={0.05}
              max={1.0}
              step={0.05}
              value={danmakuOpacity}
              disabled={busy}
              onChange={(e) => setDanmakuOpacity(Number(e.target.value))}
              className="mt-1.5 accent-vermillion"
            />
          </label>

          <label className="flex flex-col gap-1 font-mono text-xs text-muted">
            <span>畫面顯示區域（{Math.round(danmakuArea * 100)}%）</span>
            <input
              type="range"
              min={0.1}
              max={1.0}
              step={0.05}
              value={danmakuArea}
              disabled={busy}
              onChange={(e) => setDanmakuArea(Number(e.target.value))}
              className="mt-1.5 accent-vermillion"
            />
          </label>

          <label className="flex flex-col gap-1 font-mono text-xs text-muted">
            <span>每秒最大密度（0 = 不限，上限 200）</span>
            <input
              type="number"
              min={0}
              max={200}
              step={1}
              value={danmakuMaxDensity}
              disabled={busy}
              onChange={(e) =>
                setDanmakuMaxDensity(clampNumber(Number(e.target.value), 0, 200, 0))
              }
              className="rounded border border-border bg-ink px-2.5 py-1.5 text-xs text-paper outline-none focus:border-vermillion"
            />
          </label>
        </div>
      </div>
    </div>
  );
}

export default CustomSettingsSection;
