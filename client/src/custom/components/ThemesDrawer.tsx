import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, Copy, Loader2, Music, Search, X } from "lucide-react";
import {
  lookupAnimeThemes,
  type AnimeThemeLookupResult,
  type AnimeThemeSong,
} from "../api";
import { btnGhost, btnPrimary, control } from "../../pages/library/ui";

export interface ThemesDrawerProps {
  folderName: string;
  displayTitle?: string;
  bgmId?: number | null;
  onClose: () => void;
}

function themeLabel(theme: AnimeThemeSong): string {
  if (theme.label) return theme.label;
  const base = theme.type || "THEME";
  return theme.sequence ? `${base}${theme.sequence}` : theme.slug || base;
}

function formatCopyText(theme: AnimeThemeSong): string {
  const songTitle = (theme.song_title || "Untitled").trim();
  const artists = theme.artists.filter(Boolean).join(", ");
  return artists ? `${songTitle} - ${artists}` : songTitle;
}

async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to legacy textarea copy for non-secure/older WebView contexts.
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    area.style.left = "-9999px";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}

export function ThemesDrawer({
  folderName,
  displayTitle,
  bgmId,
  onClose,
}: ThemesDrawerProps) {
  const [lookupResult, setLookupResult] = useState<AnimeThemeLookupResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [searching, setSearching] = useState(false);
  const [searchQuery, setSearchQuery] = useState(displayTitle || folderName);
  const [error, setError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  const loadThemes = useCallback(
    async (opts?: { manualTitle?: string }) => {
      const isManual = !!opts?.manualTitle;
      if (isManual) setSearching(true);
      else setLoading(true);
      setError(null);

      try {
        const data = await lookupAnimeThemes(
          isManual
            ? { folderName, title: opts!.manualTitle!.trim() }
            : { folderName, bgmId, title: (displayTitle || folderName).trim() },
        );
        setLookupResult(data.result);
      } catch (err) {
        setError(err instanceof Error ? err.message : "查詢 OP/ED 資訊失敗");
      } finally {
        setLoading(false);
        setSearching(false);
      }
    },
    [folderName, bgmId, displayTitle],
  );

  useEffect(() => {
    void loadThemes();
  }, [loadThemes]);

  const handleManualSearch = (event: React.FormEvent) => {
    event.preventDefault();
    const query = searchQuery.trim();
    if (!query || searching) return;
    void loadThemes({ manualTitle: query });
  };

  const handleCopy = async (key: string, theme: AnimeThemeSong) => {
    const ok = await copyToClipboard(formatCopyText(theme));
    if (!ok) return;
    setCopiedKey(key);
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => {
      setCopiedKey((prev) => (prev === key ? null : prev));
      copyTimerRef.current = null;
    }, 1800);
  };

  const groupedThemes = useMemo(() => {
    const op: AnimeThemeSong[] = [];
    const ed: AnimeThemeSong[] = [];
    const other: AnimeThemeSong[] = [];
    for (const theme of lookupResult?.themes ?? []) {
      if (theme.type === "OP") op.push(theme);
      else if (theme.type === "ED") ed.push(theme);
      else other.push(theme);
    }
    return [
      { key: "OP", title: "片頭曲（OP）", items: op },
      { key: "ED", title: "片尾曲（ED）", items: ed },
      { key: "OTHER", title: "其他主題曲", items: other },
    ].filter((group) => group.items.length > 0);
  }, [lookupResult]);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/70">
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="themes-drawer-title"
        className="flex h-full w-full max-w-xl flex-col border-l border-border bg-surface text-paper shadow-2xl"
      >
        <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <h2 id="themes-drawer-title" className="flex items-center gap-2 font-display text-lg text-paper">
              <Music size={17} className="text-vermillion" />
              OP / ED 主題曲清單
            </h2>
            <p className="mt-0.5 truncate font-mono text-[11px] text-muted">
              {displayTitle || folderName}
              {lookupResult ? ` · ${lookupResult.anime_name}（${lookupResult.match_method}）` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className={btnGhost}
            aria-label="關閉 OP/ED 面板"
          >
            <X size={15} />
          </button>
        </div>

        <form
          onSubmit={handleManualSearch}
          className="flex items-center gap-2 border-b border-border px-5 py-3"
        >
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="搜尋 AnimeThemes 英文／羅馬音標題..."
            className={`${control} min-w-0 flex-1`}
          />
          <button type="submit" disabled={searching || !searchQuery.trim()} className={btnPrimary}>
            {searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
            搜尋
          </button>
        </form>

        {error && (
          <div
            role="alert"
            className="mx-5 mt-3 rounded-md border border-vermillion/40 bg-vermillion/10 px-3 py-2 text-xs text-vermillion"
          >
            {error}
          </div>
        )}

        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {loading ? (
            <div className="flex items-center gap-2 rounded-lg border border-border bg-ink/40 px-4 py-6 text-xs text-muted">
              <Loader2 size={14} className="animate-spin text-vermillion" />
              正在查詢 AnimeThemes.moe 主題曲資訊…
            </div>
          ) : !lookupResult || groupedThemes.length === 0 ? (
            <div className="rounded-lg border border-border bg-ink/40 px-4 py-5 text-xs text-muted">
              找不到對應的 OP / ED 資訊，請嘗試在上方輸入英文或羅馬音標題搜尋。
            </div>
          ) : (
            groupedThemes.map((group) => (
              <section key={group.key} className="space-y-2">
                <h3 className="font-display text-sm text-vermillion">{group.title}</h3>
                <div className="space-y-2">
                  {group.items.map((theme, idx) => {
                    const key = `${theme.slug}-${theme.type}-${theme.sequence ?? idx}`;
                    const isCopied = copiedKey === key;
                    return (
                      <div
                        key={key}
                        className="flex items-center justify-between gap-3 rounded-lg border border-border bg-ink/40 px-3 py-2.5"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="shrink-0 rounded border border-vermillion/40 bg-vermillion/10 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-vermillion">
                              {themeLabel(theme)}
                            </span>
                            <span className="min-w-0 break-words text-sm font-medium text-paper">
                              {theme.song_title || "未知歌名"}
                            </span>
                          </div>
                          {theme.artists.length > 0 && (
                            <p className="mt-1 break-words text-xs text-muted">
                              {theme.artists.join(" / ")}
                            </p>
                          )}
                          {theme.episodes && (
                            <p className="mt-0.5 font-mono text-[11px] text-muted">
                              適用集數：{theme.episodes}
                            </p>
                          )}
                        </div>

                        <button
                          type="button"
                          onClick={() => void handleCopy(key, theme)}
                          className={`${btnGhost} shrink-0`}
                          title={`複製「${formatCopyText(theme)}」`}
                        >
                          {isCopied ? (
                            <Check size={14} className="text-vermillion" />
                          ) : (
                            <Copy size={14} />
                          )}
                          {isCopied ? "已複製" : "複製"}
                        </button>
                      </div>
                    );
                  })}
                </div>
              </section>
            ))
          )}
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-border px-5 py-3">
          <p className="text-[11px] text-muted">資料來源：AnimeThemes.moe（僅供查詢與複製歌名／歌手）</p>
          <button type="button" onClick={onClose} className={btnGhost}>
            關閉
          </button>
        </div>
      </section>
    </div>
  );
}

export default ThemesDrawer;
