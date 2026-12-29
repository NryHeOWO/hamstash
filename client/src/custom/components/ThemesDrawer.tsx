import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, Copy, Loader2, Music, RefreshCw, Search, X } from "lucide-react";
import {
  lookupAnimeThemes,
  searchAnimeThemes,
  type AnimeThemeLookupResult,
  type AnimeThemeSearchItem,
  type AnimeThemeSong,
  type AnimeThemeTitleCandidate,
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

function footerSourceLabel(dataSource?: string): string {
  if (dataSource === "animethemes") {
    return "資料來源：AnimeThemes.moe（僅供查詢與複製歌名／歌手）";
  }
  if (dataSource === "jikan") {
    return "資料來源：MyAnimeList / Jikan（自動備援，僅供查詢與複製歌名／歌手）";
  }
  if (dataSource === "mal") {
    return "資料來源：MyAnimeList（自動備援，僅供查詢與複製歌名／歌手）";
  }
  return "資料來源：AnimeThemes.moe / MyAnimeList（Jikan 自動備援）";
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
  const [titleCandidates, setTitleCandidates] = useState<AnimeThemeTitleCandidate[]>([]);
  const [searchResults, setSearchResults] = useState<AnimeThemeSearchItem[]>([]);
  const [activeSearchIndex, setActiveSearchIndex] = useState(0);
  const [hasSearched, setHasSearched] = useState(false);
  const [loading, setLoading] = useState(true);
  const [searching, setSearching] = useState(false);
  const [loadingItemIndex, setLoadingItemIndex] = useState<number | null>(null);
  const [searchQuery, setSearchQuery] = useState(displayTitle || folderName);
  const [error, setError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  const loadInitialThemes = useCallback(async () => {
    setLoading(true);
    setError(null);
    setHasSearched(false);
    setSearchResults([]);
    setActiveSearchIndex(0);
    setLoadingItemIndex(null);

    try {
      const data = await lookupAnimeThemes({
        folderName,
        bgmId,
        title: (displayTitle || folderName).trim(),
      });
      setLookupResult(data.result);
      setTitleCandidates(data.title_candidates ?? []);
      if (data.error) {
        setError(data.error);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "查詢 OP/ED 資訊失敗");
    } finally {
      setLoading(false);
    }
  }, [folderName, bgmId, displayTitle]);

  useEffect(() => {
    void loadInitialThemes();
  }, [loadInitialThemes]);

  const runSearch = useCallback(async (rawQuery: string) => {
    const query = rawQuery.trim();
    if (!query) return;
    setSearching(true);
    setError(null);
    setHasSearched(true);
    setActiveSearchIndex(0);
    setLoadingItemIndex(null);
    try {
      const data = await searchAnimeThemes(query);
      setSearchResults(data.items ?? []);
    } catch (err) {
      setSearchResults([]);
      setError(err instanceof Error ? err.message : "搜尋 OP/ED 失敗");
    } finally {
      setSearching(false);
    }
  }, []);

  const handleSelectSearchItem = async (idx: number) => {
    setActiveSearchIndex(idx);
    const target = searchResults[idx];
    if (!target || target.themes_loaded !== false || !target.mal_id) return;

    setLoadingItemIndex(idx);
    setError(null);
    try {
      const data = await lookupAnimeThemes({
        malId: target.mal_id,
        title: target.anime_name,
      });
      if (data.error) {
        setError(data.error);
      } else if (data.result) {
        setSearchResults((prev) =>
          prev.map((item, i) =>
            i === idx
              ? {
                  ...item,
                  ...data.result!,
                  year: data.result!.year ?? item.year,
                  season: data.result!.season ?? item.season,
                  themes_loaded: true,
                }
              : item
          )
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "載入主題曲清單失敗");
    } finally {
      setLoadingItemIndex(null);
    }
  };

  const handleManualSearch = (event: React.FormEvent) => {
    event.preventDefault();
    const query = searchQuery.trim();
    if (!query || searching) return;
    void runSearch(query);
  };

  const handleRetry = () => {
    if (hasSearched && searchQuery.trim()) {
      void runSearch(searchQuery);
    } else {
      void loadInitialThemes();
    }
  };

  const activeAnime: AnimeThemeLookupResult | AnimeThemeSearchItem | null = hasSearched
    ? (searchResults[activeSearchIndex] ?? null)
    : lookupResult;

  const activeSubtitle = useMemo(() => {
    if (!activeAnime) return "";
    const extra: string[] = [];
    if ("year" in activeAnime && activeAnime.year) extra.push(String(activeAnime.year));
    if ("season" in activeAnime && activeAnime.season) extra.push(activeAnime.season);
    if (extra.length > 0) return `${activeAnime.anime_name}（${extra.join(" ")}）`;
    return `${activeAnime.anime_name}（${activeAnime.match_method}）`;
  }, [activeAnime]);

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
    for (const theme of activeAnime?.themes ?? []) {
      if (theme.type === "OP") op.push(theme);
      else if (theme.type === "ED") ed.push(theme);
      else other.push(theme);
    }
    return [
      { key: "OP", title: "片頭曲（OP）", items: op },
      { key: "ED", title: "片尾曲（ED）", items: ed },
      { key: "OTHER", title: "其他主題曲", items: other },
    ].filter((group) => group.items.length > 0);
  }, [activeAnime]);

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
              {activeSubtitle ? ` · ${activeSubtitle}` : ""}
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

        <div className="space-y-2.5 border-b border-border px-5 py-3">
          <form onSubmit={handleManualSearch} className="flex items-center gap-2">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜尋英文／羅馬音標題..."
              className={`${control} min-w-0 flex-1`}
            />
            <button type="submit" disabled={searching || !searchQuery.trim()} className={btnPrimary}>
              {searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
              搜尋
            </button>
          </form>
          {titleCandidates.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {titleCandidates.map((cand) => {
                const isActive =
                  searchQuery.trim().toLowerCase() === cand.query.trim().toLowerCase();
                return (
                  <button
                    key={`${cand.source}-${cand.query}`}
                    type="button"
                    disabled={searching}
                    onClick={() => {
                      setSearchQuery(cand.query);
                      void runSearch(cand.query);
                    }}
                    className={`rounded-md border px-2 py-1 text-[11px] transition-colors disabled:opacity-60 ${
                      isActive
                        ? "border-vermillion/60 bg-vermillion/15 text-vermillion"
                        : "border-border bg-ink/40 text-paper/90 hover:border-vermillion/50 hover:text-vermillion"
                    }`}
                    title={`使用「${cand.query}」搜尋主題曲`}
                  >
                    {cand.query} <span className="text-muted">({cand.label})</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {error && (
          <div
            role="alert"
            className="mx-5 mt-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-vermillion/40 bg-vermillion/10 px-3 py-2 text-xs text-vermillion"
          >
            <span className="min-w-0 flex-1 leading-relaxed">{error}</span>
            <button
              type="button"
              onClick={handleRetry}
              disabled={loading || searching}
              className="inline-flex shrink-0 items-center gap-1 rounded border border-vermillion/50 px-2 py-0.5 text-[11px] hover:bg-vermillion/15 disabled:opacity-60"
            >
              <RefreshCw size={12} />
              重試
            </button>
          </div>
        )}

        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {loading || searching ? (
            <div className="flex items-center gap-2 rounded-lg border border-border bg-ink/40 px-4 py-6 text-xs text-muted">
              <Loader2 size={14} className="animate-spin text-vermillion" />
              正在查詢 OP / ED 主題曲資訊…
            </div>
          ) : (
            <>
              {hasSearched && searchResults.length > 1 && (
                <section className="space-y-2">
                  <div className="text-[11px] text-muted">
                    找到 {searchResults.length} 個相關條目，可切換季度／版本：
                  </div>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {searchResults.map((item, idx) => {
                      const selected = idx === activeSearchIndex;
                      const isItemLoading = loadingItemIndex === idx;
                      const metaParts = [
                        item.year ? String(item.year) : null,
                        item.season || null,
                        isItemLoading
                          ? "載入中…"
                          : item.themes_loaded === false
                            ? "點選載入"
                            : `${item.themes.length} 首`,
                      ].filter(Boolean);
                      return (
                        <button
                          key={`${item.anime_slug}-${idx}`}
                          type="button"
                          onClick={() => void handleSelectSearchItem(idx)}
                          className={`rounded-lg border px-3 py-2 text-left transition-colors ${
                            selected
                              ? "border-vermillion bg-vermillion/15 text-paper"
                              : "border-border bg-ink/40 text-paper/90 hover:border-vermillion/50 hover:bg-surface-hover"
                          }`}
                        >
                          <div className="truncate text-xs font-medium" title={item.anime_name}>
                            {item.anime_name}
                          </div>
                          <div className="mt-0.5 font-mono text-[10px] text-muted">
                            {metaParts.join(" · ")}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </section>
              )}

              {loadingItemIndex === activeSearchIndex ? (
                <div className="flex items-center gap-2 rounded-lg border border-border bg-ink/40 px-4 py-6 text-xs text-muted">
                  <Loader2 size={14} className="animate-spin text-vermillion" />
                  正在載入該條目的 OP / ED 清單…
                </div>
              ) : !activeAnime && error ? null : !activeAnime || groupedThemes.length === 0 ? (
                <div className="rounded-lg border border-border bg-ink/40 px-4 py-5 text-xs text-muted">
                  找不到對應的 OP / ED 資訊，請點選上方候選標題或手動輸入英文／羅馬音標題搜尋。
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
            </>
          )}
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-border px-5 py-3">
          <p className="text-[11px] text-muted">{footerSourceLabel(activeAnime?.data_source)}</p>
          <button type="button" onClick={onClose} className={btnGhost}>
            關閉
          </button>
        </div>
      </section>
    </div>
  );
}

export default ThemesDrawer;
