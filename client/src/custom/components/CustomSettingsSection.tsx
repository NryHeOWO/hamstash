import { useEffect, useState } from "react";
import { CheckCircle2, KeyRound, Loader2, MessageSquareText, Save, Trash2 } from "lucide-react";
import {
  getCustomSettings,
  updateCustomSettings,
  type CustomSettings,
  type CustomSettingsPatch,
  type PreferredSubLang,
} from "../api";
import {
  DEFAULT_DANMAKU_STYLE,
  normalizeDanmakuStyle,
  type DanmakuStyleConfig,
} from "../danmakuStyle";
import { DanmakuStylePanel } from "./DanmakuStylePanel";
import { PREFERRED_SUB_LANG_OPTIONS } from "./danmakuShared";
import { seg, segOff, segOn } from "../../pages/library/ui";

const DEFAULT_FORK_CHANGELOG_URL =
  "https://raw.githubusercontent.com/NryHeOWO/hamstash/feat/custom/CHANGELOG.fork.md";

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
  const [preferredSubLang, setPreferredSubLang] = useState<PreferredSubLang>("cht");
  const [danmakuStyle, setDanmakuStyle] = useState<DanmakuStyleConfig>(() => ({
    ...DEFAULT_DANMAKU_STYLE,
    blocked_keywords: [],
  }));

  const applyServerState = (cfg: CustomSettings) => {
    setLoaded(cfg);
    setChangelogUrl(cfg.changelog_url);
    setPreferredSubLang(cfg.preferred_sub_lang ?? "cht");
    setDanmakuStyle(normalizeDanmakuStyle(cfg.danmaku_style, cfg));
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
      const normalizedStyle = normalizeDanmakuStyle(danmakuStyle);
      const patch: CustomSettingsPatch = {
        changelog_url: changelogUrl.trim(),
        preferred_sub_lang: preferredSubLang,
        danmaku_style: normalizedStyle,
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
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2 text-sm">
              <MessageSquareText size={14} className="text-vermillion" />
              <span>彈幕 ASS 預設樣式</span>
            </div>
            <p className="mt-1 font-mono text-[11px] text-muted">
              在影視庫開啟「抓取彈幕」或「批量彈幕」時自動帶入的預設排版與過濾參數（調整後請點上方「儲存自訂設定」）。
            </p>
          </div>
        </div>

        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded border border-border bg-ink/40 p-3">
          <div>
            <p className="text-xs font-medium text-paper">內封字幕合併偏好</p>
            <p className="mt-0.5 font-mono text-[11px] text-muted">
              自動合併 MKV 多條內封中文字幕軌（如 LoliHouse 簡繁雙軌）時優先選取的語言。
            </p>
          </div>
          <div className={seg} role="radiogroup" aria-label="內封字幕合併偏好">
            {PREFERRED_SUB_LANG_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                role="radio"
                aria-checked={preferredSubLang === opt.value}
                disabled={busy}
                onClick={() => setPreferredSubLang(opt.value)}
                className={preferredSubLang === opt.value ? segOn : segOff}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <DanmakuStylePanel
          value={danmakuStyle}
          onChange={setDanmakuStyle}
          disabled={busy}
        />
      </div>
    </div>
  );
}

export default CustomSettingsSection;
