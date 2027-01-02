import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookmarkCheck,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  Loader2,
  MessageSquareText,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Square,
  X,
} from "lucide-react";
import { customFetch, getCustomSettings, updateCustomSettings } from "../api";
import {
  DEFAULT_DANMAKU_STYLE,
  normalizeDanmakuStyle,
  type DanmakuStyleConfig,
} from "../danmakuStyle";
import { DanmakuStylePanel } from "./DanmakuStylePanel";
import { episodeLabel } from "../../pages/library/sort";
import type { Episode } from "../../pages/library/types";
import { btnGhost, btnPrimary, control, seg, segOff, segOn } from "../../pages/library/ui";
import {
  formatEmbeddedTrackBadge,
  formatEmbeddedTrackOption,
  PREFERRED_SUB_LANG_OPTIONS,
  rememberedToSearchItem,
  sleepAbortable,
  type BatchStatusItem,
  type BatchStatusResponse,
  type DanmakuContextResponse,
  type DanmakuEpisodeItem,
  type DanmakuSource,
  type DownloadResponse,
  type EpisodesResponse,
  type OutputMode,
  type PreferredSubLang,
  type SearchResponse,
  type SearchResultItem,
} from "./danmakuShared";

const POLITE_DELAY_MS = 750;

type RowState = "idle" | "running" | "success" | "skipped" | "error";

interface RowStatusInfo {
  state: RowState;
  message?: string;
}

export interface BatchDanmakuDialogProps {
  folderName: string;
  displayTitle: string;
  animeBgmId: number | null;
  seasons: [string, Episode[]][];
  seasonOwners?: Record<string, { bgm_id: number; name: string }>;
  initialSeason?: string;
  onSuccess?: (message: string) => void;
  onClose: () => void;
}

function rowHasTargetDanmaku(status: BatchStatusItem | undefined, mode: OutputMode): boolean {
  if (!status) return false;
  if (mode === "standalone") return status.has_danmaku_ass;
  if (mode === "merged") return status.has_merged_ass;
  return status.has_danmaku_ass && status.has_merged_ass;
}

export function BatchDanmakuDialog({
  folderName,
  displayTitle,
  animeBgmId,
  seasons,
  seasonOwners,
  initialSeason,
  onSuccess,
  onClose,
}: BatchDanmakuDialogProps) {
  const [selectedSeason, setSelectedSeason] = useState<string>(
    () => initialSeason || seasons[0]?.[0] || ""
  );
  const seasonEpisodes = useMemo(
    () => seasons.find(([name]) => name === selectedSeason)?.[1] ?? [],
    [seasons, selectedSeason]
  );
  const seasonOwner = seasonOwners?.[selectedSeason];
  const seasonBgmId = seasonOwner?.bgm_id ?? animeBgmId;
  const seasonTitle = seasonOwner?.name || displayTitle || folderName;

  const [source, setSource] = useState<DanmakuSource>("bilibili");
  const [query, setQuery] = useState(seasonTitle);
  const [context, setContext] = useState<DanmakuContextResponse | null>(null);
  const [usedRemembered, setUsedRemembered] = useState(false);

  const [searching, setSearching] = useState(false);
  const [searchResults, setSearchResults] = useState<SearchResultItem[]>([]);
  const [searchAttempted, setSearchAttempted] = useState(false);
  const [selectedWork, setSelectedWork] = useState<SearchResultItem | null>(null);

  const [episodesLoading, setEpisodesLoading] = useState(false);
  const [remoteEpisodes, setRemoteEpisodes] = useState<DanmakuEpisodeItem[]>([]);

  const [statusMap, setStatusMap] = useState<Record<string, BatchStatusItem>>({});
  const [embeddedTool, setEmbeddedTool] = useState<string | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);

  const [checkedMap, setCheckedMap] = useState<Record<string, boolean>>({});
  const [pairMap, setPairMap] = useState<Record<string, string>>({});
  const [rowStatusMap, setRowStatusMap] = useState<Record<string, RowStatusInfo>>({});
  const [skipExisting, setSkipExisting] = useState(true);

  const [mode, setMode] = useState<OutputMode>("standalone");
  const [preferredSubLang, setPreferredSubLang] = useState<PreferredSubLang>("cht");
  const [showStyleControls, setShowStyleControls] = useState(false);
  const [styleConfig, setStyleConfig] = useState<DanmakuStyleConfig>(() => ({
    ...DEFAULT_DANMAKU_STYLE,
    blocked_keywords: [],
  }));
  const [timeOffsetSec, setTimeOffsetSec] = useState(0);

  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [summaryText, setSummaryText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [brokenCovers, setBrokenCovers] = useState<Record<string, boolean>>({});

  const abortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      abortRef.current?.abort();
    };
  }, []);

  const orderedLocalEpisodes = useMemo(() => {
    return [...seasonEpisodes].sort((a, b) => {
      const na = statusMap[a.rel_path]?.episode_num;
      const nb = statusMap[b.rel_path]?.episode_num;
      if (typeof na === "number" && typeof nb === "number" && na !== nb) return na - nb;
      return a.filename.localeCompare(b.filename, "zh-CN", { numeric: true });
    });
  }, [seasonEpisodes, statusMap]);

  const loadBatchStatus = useCallback(async (eps: Episode[], langOverride?: PreferredSubLang) => {
    if (eps.length === 0) {
      setStatusMap({});
      return;
    }
    setStatusLoading(true);
    try {
      const body: Record<string, unknown> = { rel_paths: eps.map((ep) => ep.rel_path) };
      if (langOverride) {
        body.preferred_sub_lang = langOverride;
      }
      const data = await customFetch<BatchStatusResponse>("/custom/danmaku/batch-status", {
        method: "POST",
        body: JSON.stringify(body),
      });
      if (!mountedRef.current) return;
      const nextMap: Record<string, BatchStatusItem> = {};
      for (const item of data.items) nextMap[item.rel_path] = item;
      setStatusMap(nextMap);
      setEmbeddedTool(data.embedded_sub_tool);
      if (data.preferred_sub_lang) {
        setPreferredSubLang(data.preferred_sub_lang);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setError(err instanceof Error ? err.message : "讀取本地彈幕狀態失敗");
    } finally {
      if (mountedRef.current) setStatusLoading(false);
    }
  }, []);

  const loadRemoteEpisodes = useCallback(
    async (item: SearchResultItem, opts?: { fromRemembered?: boolean }) => {
      setSelectedWork(item);
      setEpisodesLoading(true);
      setError(null);
      setSummaryText(null);
      setUsedRemembered(!!opts?.fromRemembered);
      try {
        const params = new URLSearchParams({ source: item.source, id: item.id });
        const data = await customFetch<EpisodesResponse>(`/custom/danmaku/episodes?${params.toString()}`);
        if (!mountedRef.current) return;
        setRemoteEpisodes(data.episodes);
        if (data.warning) setWarning(data.warning);
      } catch (err) {
        if (!mountedRef.current) return;
        setRemoteEpisodes([]);
        setError(err instanceof Error ? err.message : "取得遠端分集清單失敗");
      } finally {
        if (mountedRef.current) setEpisodesLoading(false);
      }
    },
    []
  );

  // Load default danmaku styles once
  useEffect(() => {
    let active = true;
    void getCustomSettings()
      .then((cfg) => {
        if (!active) return;
        setStyleConfig(normalizeDanmakuStyle(cfg.danmaku_style, cfg));
        if (cfg.preferred_sub_lang) {
          setPreferredSubLang(cfg.preferred_sub_lang);
        }
      })
      .catch(() => {
        // Keep built-in defaults.
      });
    return () => {
      active = false;
    };
  }, []);

  // Reload status + context whenever selected season changes
  useEffect(() => {
    let active = true;
    setError(null);
    setWarning(null);
    setSummaryText(null);
    setRowStatusMap({});
    setSearchResults([]);
    setSearchAttempted(false);
    setSelectedWork(null);
    setRemoteEpisodes([]);
    setPairMap({});
    setCheckedMap({});
    setUsedRemembered(false);
    setQuery(seasonTitle);

    void loadBatchStatus(seasonEpisodes);

    const params = new URLSearchParams();
    if (folderName) params.set("folder_name", folderName);
    if (selectedSeason) params.set("season", selectedSeason);
    if (seasonBgmId) params.set("bgm_id", String(seasonBgmId));
    if (seasonTitle.trim()) params.set("title", seasonTitle.trim());

    void customFetch<DanmakuContextResponse>(`/custom/danmaku/context?${params.toString()}`)
      .then((ctx) => {
        if (!active) return;
        setContext(ctx);
        const lastSrc = ctx.remembered?.last_source;
        const entry = lastSrc ? ctx.remembered?.sources?.[lastSrc] : undefined;
        if (lastSrc && entry) {
          const item = rememberedToSearchItem(entry);
          setSource(lastSrc);
          setQuery(entry.title || (lastSrc === "bahamut" ? ctx.taiwan_title || seasonTitle : seasonTitle));
          setSearchResults([item]);
          void loadRemoteEpisodes(item, { fromRemembered: true });
        } else if (source === "bahamut" && ctx.taiwan_title) {
          setQuery(ctx.taiwan_title);
        }
      })
      .catch(() => {
        // Keep fallback title.
      });

    return () => {
      active = false;
    };
    // Intentionally omit `source` so switching tabs doesn't re-fetch season status.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [folderName, loadBatchStatus, loadRemoteEpisodes, seasonBgmId, seasonEpisodes, seasonTitle, selectedSeason]);

  // Auto 1-to-1 pair local episodes to remote episodes whenever either list refreshes
  useEffect(() => {
    if (remoteEpisodes.length === 0 || orderedLocalEpisodes.length === 0) return;
    const byNum = new Map<number, DanmakuEpisodeItem>();
    for (const rep of remoteEpisodes) {
      if (typeof rep.episode_num === "number" && !byNum.has(rep.episode_num)) {
        byNum.set(rep.episode_num, rep);
      }
    }
    const nextPair: Record<string, string> = {};
    const nextChecked: Record<string, boolean> = {};
    for (const localEp of orderedLocalEpisodes) {
      const status = statusMap[localEp.rel_path];
      const matched = status?.episode_num != null ? byNum.get(status.episode_num) : undefined;
      if (matched) {
        nextPair[localEp.rel_path] = matched.episode_id;
        nextChecked[localEp.rel_path] = !skipExisting || !rowHasTargetDanmaku(status, mode);
      } else {
        nextChecked[localEp.rel_path] = false;
      }
    }
    setPairMap(nextPair);
    setCheckedMap(nextChecked);
    setRowStatusMap({});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [remoteEpisodes]);

  const switchSource = (next: DanmakuSource) => {
    if (next === source || running) return;
    setSource(next);
    setSearchResults([]);
    setSearchAttempted(false);
    setSelectedWork(null);
    setRemoteEpisodes([]);
    setPairMap({});
    setCheckedMap({});
    setRowStatusMap({});
    setError(null);
    setWarning(null);
    setSummaryText(null);
    setUsedRemembered(false);

    const rememberedEntry = context?.remembered?.sources?.[next];
    if (rememberedEntry) {
      const item = rememberedToSearchItem(rememberedEntry);
      setQuery(rememberedEntry.title || (next === "bahamut" ? context?.taiwan_title || seasonTitle : seasonTitle));
      setSearchResults([item]);
      void loadRemoteEpisodes(item, { fromRemembered: true });
      return;
    }

    setQuery(next === "bahamut" ? context?.taiwan_title || seasonTitle : seasonTitle);
  };

  const runSearch = async (searchText: string, includeFallbackQueries: boolean) => {
    const trimmed = searchText.trim();
    if (!trimmed || running || searching || episodesLoading) return;
    setSearching(true);
    setSearchAttempted(true);
    setError(null);
    setWarning(null);
    setSummaryText(null);
    setSelectedWork(null);
    setRemoteEpisodes([]);
    setUsedRemembered(false);
    try {
      const payload: Record<string, unknown> = { source, query: trimmed };
      if (source === "bahamut" && includeFallbackQueries && context?.candidates?.length) {
        payload.fallback_queries = context.candidates.map((c) => c.query).slice(0, 8);
      }
      const data = await customFetch<SearchResponse>("/custom/danmaku/search", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (!mountedRef.current) return;
      setSearchResults(data.items);
      if (data.warning) setWarning(data.warning);
      if (data.items.length === 1 && data.items[0].direct) {
        await loadRemoteEpisodes(data.items[0]);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setSearchResults([]);
      setError(err instanceof Error ? err.message : "搜尋彈幕來源失敗");
    } finally {
      if (mountedRef.current) setSearching(false);
    }
  };

  const handleSearch = (event: React.FormEvent) => {
    event.preventDefault();
    const isPrefilled =
      source === "bahamut" &&
      query.trim().toLowerCase() === (context?.taiwan_title || seasonTitle).trim().toLowerCase();
    void runSearch(query, isPrefilled);
  };

  const checkedCount = useMemo(
    () => orderedLocalEpisodes.filter((ep) => checkedMap[ep.rel_path] && pairMap[ep.rel_path]).length,
    [checkedMap, orderedLocalEpisodes, pairMap]
  );

  const failedRows = useMemo(
    () => orderedLocalEpisodes.filter((ep) => rowStatusMap[ep.rel_path]?.state === "error"),
    [orderedLocalEpisodes, rowStatusMap]
  );

  const hasMkvEpisode = useMemo(
    () => orderedLocalEpisodes.some((ep) => statusMap[ep.rel_path]?.is_mkv),
    [orderedLocalEpisodes, statusMap]
  );

  const switchPreferredSubLang = (next: PreferredSubLang) => {
    if (next === preferredSubLang || running) return;
    setPreferredSubLang(next);
    void loadBatchStatus(seasonEpisodes, next);
  };

  const executeBatch = async (targets: Episode[]) => {
    if (running || targets.length === 0) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setRunning(true);
    setError(null);
    setSummaryText(null);
    setProgress({ done: 0, total: targets.length });

    let succeeded = 0;
    let skipped = 0;
    let failed = 0;
    let fallbackCount = 0;
    let aborted = false;
    let didActualDownloadBefore = false;

    for (let i = 0; i < targets.length; i++) {
      if (controller.signal.aborted) {
        aborted = true;
        break;
      }
      const ep = targets[i];
      const remoteId = pairMap[ep.rel_path];
      const status = statusMap[ep.rel_path];
      if (!remoteId) {
        skipped += 1;
        setRowStatusMap((prev) => ({
          ...prev,
          [ep.rel_path]: { state: "skipped", message: "未配對遠端分集" },
        }));
        setProgress({ done: i + 1, total: targets.length });
        continue;
      }
      if (skipExisting && rowHasTargetDanmaku(status, mode)) {
        skipped += 1;
        setRowStatusMap((prev) => ({
          ...prev,
          [ep.rel_path]: { state: "skipped", message: "已有彈幕，已跳過" },
        }));
        setProgress({ done: i + 1, total: targets.length });
        continue;
      }

      if (didActualDownloadBefore) {
        try {
          await sleepAbortable(POLITE_DELAY_MS, controller.signal);
        } catch {
          aborted = true;
          break;
        }
      }

      setRowStatusMap((prev) => ({
        ...prev,
        [ep.rel_path]: { state: "running", message: "下載中…" },
      }));

      try {
        const normalizedStyle = normalizeDanmakuStyle(styleConfig);
        const payload: Record<string, unknown> = {
          rel_path: ep.rel_path,
          source,
          episode_id: remoteId,
          mode,
          preferred_sub_lang: preferredSubLang,
          danmaku_style: normalizedStyle,
          time_offset_sec: timeOffsetSec,
        };
        if ((mode === "merged" || mode === "both") && status?.best_merge_sub) {
          payload.merge_target_sub = status.best_merge_sub;
        }
        if (seasonBgmId) payload.bgm_id = seasonBgmId;
        if (selectedSeason) payload.season = selectedSeason;
        if (folderName) payload.folder_name = folderName;
        if (selectedWork) {
          payload.work_id = selectedWork.id;
          payload.work_title = selectedWork.title;
          payload.work_cover = selectedWork.cover;
          payload.work_subtitle = selectedWork.subtitle;
          payload.work_episode_count = selectedWork.episode_count;
        }

        const res = await customFetch<DownloadResponse>("/custom/danmaku/download", {
          method: "POST",
          body: JSON.stringify(payload),
          signal: controller.signal,
        });
        didActualDownloadBefore = true;
        succeeded += 1;
        if (res.fallback_to_standalone) fallbackCount += 1;
        if (!mountedRef.current) return;
        setRowStatusMap((prev) => ({
          ...prev,
          [ep.rel_path]: {
            state: "success",
            message: res.fallback_to_standalone
              ? `已退回獨立檔（${res.rendered_count} 條）`
              : `完成（${res.rendered_count} 條）`,
          },
        }));
        setStatusMap((prev) => {
          const cur = prev[ep.rel_path];
          if (!cur) return prev;
          return {
            ...prev,
            [ep.rel_path]: {
              ...cur,
              has_danmaku_ass: cur.has_danmaku_ass || res.files.some((f) => f.kind === "standalone"),
              has_merged_ass: cur.has_merged_ass || res.files.some((f) => f.kind === "merged"),
            },
          };
        });
      } catch (err) {
        didActualDownloadBefore = true;
        if (controller.signal.aborted || (err instanceof DOMException && err.name === "AbortError")) {
          aborted = true;
          if (mountedRef.current) {
            setRowStatusMap((prev) => ({
              ...prev,
              [ep.rel_path]: { state: "idle", message: "已中止" },
            }));
          }
          break;
        }
        failed += 1;
        if (!mountedRef.current) return;
        setRowStatusMap((prev) => ({
          ...prev,
          [ep.rel_path]: {
            state: "error",
            message: err instanceof Error ? err.message : "下載失敗",
          },
        }));
      }

      if (mountedRef.current) {
        setProgress({ done: i + 1, total: targets.length });
      }
    }

    if (!mountedRef.current) return;
    setRunning(false);
    abortRef.current = null;

    const parts = [`成功 ${succeeded}`];
    if (skipped > 0) parts.push(`跳過 ${skipped}`);
    if (failed > 0) parts.push(`失敗 ${failed}`);
    if (fallbackCount > 0) parts.push(`退回獨立檔 ${fallbackCount}`);
    const summary = `批量彈幕${aborted ? "已中止" : "完成"}（${parts.join(" · ")}）`;

    if (!aborted && failed === 0 && (succeeded > 0 || skipped > 0)) {
      onSuccess?.(summary);
      onClose();
      return;
    }
    setSummaryText(summary);
  };

  const handleStart = () => {
    const targets = orderedLocalEpisodes.filter(
      (ep) => checkedMap[ep.rel_path] && pairMap[ep.rel_path]
    );
    void executeBatch(targets);
  };

  const handleRetryFailed = () => {
    void executeBatch(failedRows);
  };

  const toggleAll = (checked: boolean) => {
    const next: Record<string, boolean> = {};
    for (const ep of orderedLocalEpisodes) {
      next[ep.rel_path] = checked && !!pairMap[ep.rel_path];
    }
    setCheckedMap(next);
  };

  const busy = searching || episodesLoading || running;
  const pct = progress && progress.total > 0 ? Math.round((progress.done / progress.total) * 100) : 0;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/75 p-4">
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="batch-danmaku-title"
        className="flex max-h-[92vh] w-full max-w-5xl flex-col rounded-xl border border-border bg-surface p-5 text-paper shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="batch-danmaku-title" className="flex items-center gap-2 text-lg font-medium">
              <MessageSquareText size={18} className="text-vermillion" />
              批量下載彈幕
            </h2>
            <p className="mt-1 truncate text-xs text-muted">
              {seasonTitle}
              {selectedSeason ? ` · ${selectedSeason}` : ""}
              {orderedLocalEpisodes.length > 0 ? ` · 本地共 ${orderedLocalEpisodes.length} 集` : ""}
            </p>
          </div>
          <button
            type="button"
            aria-label="關閉批量彈幕視窗"
            disabled={running}
            onClick={onClose}
            className={btnGhost}
          >
            <X size={16} />
          </button>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            {seasons.length > 1 && (
              <select
                aria-label="選擇季度"
                value={selectedSeason}
                disabled={running}
                onChange={(e) => setSelectedSeason(e.target.value)}
                className={control}
              >
                {seasons.map(([name, eps]) => (
                  <option key={name} value={name}>
                    {name}（{eps.length} 集）
                  </option>
                ))}
              </select>
            )}
            <div className={seg} role="tablist" aria-label="彈幕來源">
              <button
                type="button"
                role="tab"
                aria-selected={source === "bilibili"}
                disabled={running}
                onClick={() => switchSource("bilibili")}
                className={source === "bilibili" ? segOn : segOff}
              >
                Bilibili
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={source === "bahamut"}
                disabled={running}
                onClick={() => switchSource("bahamut")}
                className={source === "bahamut" ? segOn : segOff}
              >
                巴哈姆特動畫瘋
              </button>
            </div>
          </div>
          {usedRemembered && (
            <span className="inline-flex items-center gap-1 rounded border border-vermillion/40 bg-vermillion/10 px-2 py-0.5 text-[11px] text-vermillion">
              <BookmarkCheck size={12} />
              已載入上次對應作品
            </span>
          )}
        </div>

        <form className="mt-3 flex flex-wrap gap-2" onSubmit={handleSearch}>
          <input
            aria-label="批量彈幕搜尋關鍵字"
            value={query}
            disabled={busy}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={
              source === "bilibili"
                ? "輸入關鍵字或貼上 ep/ss/BV 連結"
                : "輸入台灣譯名／關鍵字或貼上動畫瘋連結 / sn"
            }
            className={`${control} min-w-56 flex-1`}
          />
          <button type="submit" disabled={busy || !query.trim()} className={btnPrimary}>
            {searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
            搜尋
          </button>
        </form>

        {source === "bahamut" && context?.candidates && context.candidates.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-muted">候選譯名：</span>
            {context.candidates.map((cand) => (
              <button
                key={`${cand.source}:${cand.query}`}
                type="button"
                disabled={busy}
                onClick={() => {
                  setQuery(cand.query);
                  void runSearch(cand.query, false);
                }}
                className="rounded-full border border-border bg-ink/40 px-2.5 py-0.5 text-[11px] text-paper transition-colors hover:border-vermillion hover:text-vermillion"
              >
                {cand.query}
                <span className="ml-1 text-[10px] text-muted">({cand.label})</span>
              </button>
            ))}
          </div>
        )}

        <div className="mt-3 min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-md border border-vermillion/50 bg-vermillion/10 p-2.5 text-xs text-vermillion"
            >
              <AlertTriangle size={14} className="mt-0.5 shrink-0" />
              <span className="leading-relaxed">{error}</span>
            </div>
          )}

          {warning && (
            <div className="flex items-start gap-2 rounded-md border border-border bg-ink/40 p-2.5 text-xs text-muted">
              <AlertTriangle size={14} className="mt-0.5 shrink-0 text-vermillion" />
              <span className="leading-relaxed">{warning}</span>
            </div>
          )}

          {summaryText && (
            <div
              role="status"
              className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-vermillion/40 bg-vermillion/10 px-3 py-2 text-xs text-paper"
            >
              <span>{summaryText}</span>
              {failedRows.length > 0 && !running && (
                <button type="button" onClick={handleRetryFailed} className={btnPrimary}>
                  <RotateCcw size={12} />
                  重試失敗項目（{failedRows.length}）
                </button>
              )}
            </div>
          )}

          {searchResults.length > 0 && (
            <div className="grid max-h-32 grid-cols-1 gap-2 overflow-y-auto sm:grid-cols-2">
              {searchResults.map((item) => {
                const active = selectedWork?.id === item.id;
                return (
                  <button
                    key={`${item.source}:${item.id}`}
                    type="button"
                    disabled={busy}
                    onClick={() => void loadRemoteEpisodes(item)}
                    className={`flex items-center gap-2.5 rounded-lg border p-2 text-left transition-colors ${
                      active
                        ? "border-vermillion bg-vermillion/10"
                        : "border-border bg-ink/40 hover:border-vermillion/60"
                    }`}
                  >
                    {item.cover && !brokenCovers[item.id] && (
                      <img
                        src={item.cover}
                        alt=""
                        referrerPolicy="no-referrer"
                        onError={() => setBrokenCovers((prev) => ({ ...prev, [item.id]: true }))}
                        className="h-10 w-7 shrink-0 rounded object-cover"
                      />
                    )}
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs font-medium text-paper">{item.title}</p>
                      <p className="truncate text-[11px] text-muted">
                        {item.subtitle || item.id}
                        {item.episode_count ? ` · ${item.episode_count} 集` : ""}
                      </p>
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {searchAttempted && !searching && searchResults.length === 0 && !error && (
            <p className="text-xs text-muted">
              未找到相符結果，可點擊候選譯名、簡化關鍵字，或貼上連結／ID。
            </p>
          )}

          {(episodesLoading || statusLoading) && (
            <p className="flex items-center gap-2 text-xs text-muted">
              <Loader2 size={14} className="animate-spin text-vermillion" />
              正在載入分集與本地狀態…
            </p>
          )}

          {/* Episode pairing list */}
          <div className="rounded-lg border border-border bg-ink/30 p-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-3">
                <span className="font-medium text-paper">
                  分集配對（已選 {checkedCount} / {orderedLocalEpisodes.length}）
                </span>
                <label className="flex cursor-pointer items-center gap-1.5 text-muted">
                  <input
                    type="checkbox"
                    checked={skipExisting}
                    disabled={running}
                    onChange={(e) => setSkipExisting(e.target.checked)}
                    className="accent-vermillion"
                  />
                  跳過已有彈幕的集數
                </label>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={running || remoteEpisodes.length === 0}
                  onClick={() => toggleAll(true)}
                  className={btnGhost}
                >
                  全選已配對
                </button>
                <button
                  type="button"
                  disabled={running}
                  onClick={() => toggleAll(false)}
                  className={btnGhost}
                >
                  全不選
                </button>
              </div>
            </div>

            <div className="max-h-60 divide-y divide-border/70 overflow-y-auto rounded-md border border-border bg-surface">
              {orderedLocalEpisodes.map((ep) => {
                const st = statusMap[ep.rel_path];
                const info = rowStatusMap[ep.rel_path];
                const pairedId = pairMap[ep.rel_path] || "";
                const checked = !!checkedMap[ep.rel_path];
                const epLabel = episodeLabel(ep.filename);
                return (
                  <div
                    key={ep.rel_path}
                    className="flex flex-wrap items-center gap-2 px-2.5 py-2 text-xs"
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={running}
                      onChange={(e) =>
                        setCheckedMap((prev) => ({ ...prev, [ep.rel_path]: e.target.checked }))
                      }
                      className="accent-vermillion"
                    />
                    <div className="min-w-44 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-medium text-paper">{epLabel ?? ep.filename}</span>
                        {st?.has_danmaku_ass && (
                          <span className="rounded border border-border bg-ink/40 px-1.5 py-0.5 text-[10px] text-muted">
                            已有 .danmaku.ass
                          </span>
                        )}
                        {st?.has_merged_ass && (
                          <span className="rounded border border-border bg-ink/40 px-1.5 py-0.5 text-[10px] text-muted">
                            已有合併檔
                          </span>
                        )}
                        {st?.best_merge_sub ? (
                          <span
                            title={st.best_merge_sub}
                            className="rounded border border-vermillion/35 bg-vermillion/10 px-1.5 py-0.5 text-[10px] text-vermillion"
                          >
                            外掛 .ass
                          </span>
                        ) : st?.is_mkv && st.embedded_best_track ? (
                          <span
                            title={formatEmbeddedTrackOption(st.embedded_best_track)}
                            className="rounded border border-vermillion/35 bg-vermillion/10 px-1.5 py-0.5 text-[10px] text-vermillion"
                          >
                            {formatEmbeddedTrackBadge(st.embedded_best_track)}
                          </span>
                        ) : st?.is_mkv && embeddedTool ? (
                          <span
                            title={st.embedded_reason ?? undefined}
                            className="rounded border border-border bg-ink/40 px-1.5 py-0.5 text-[10px] text-muted"
                          >
                            內封無可用軌
                          </span>
                        ) : st?.is_mkv ? (
                          <span
                            title={st.embedded_reason ?? undefined}
                            className="rounded border border-border bg-ink/40 px-1.5 py-0.5 text-[10px] text-muted"
                          >
                            缺抽取工具
                          </span>
                        ) : null}
                      </div>
                      <p className="truncate font-mono text-[10px] text-muted">{ep.filename}</p>
                    </div>

                    <select
                      aria-label={`${ep.filename} 對應遠端分集`}
                      value={pairedId}
                      disabled={running || remoteEpisodes.length === 0}
                      onChange={(e) => {
                        const val = e.target.value;
                        setPairMap((prev) => ({ ...prev, [ep.rel_path]: val }));
                        if (val) {
                          setCheckedMap((prev) => ({ ...prev, [ep.rel_path]: true }));
                        }
                      }}
                      className={`${control} w-44 text-[11px]`}
                    >
                      <option value="">（未配對）</option>
                      {remoteEpisodes.map((rep) => (
                        <option key={rep.episode_id} value={rep.episode_id}>
                          {rep.title}
                          {rep.long_title ? ` - ${rep.long_title}` : ""}
                        </option>
                      ))}
                    </select>

                    <div className="w-32 shrink-0 text-right text-[11px]">
                      {info?.state === "running" && (
                        <span className="inline-flex items-center gap-1 text-vermillion">
                          <Loader2 size={12} className="animate-spin" />
                          下載中
                        </span>
                      )}
                      {info?.state === "success" && (
                        <span className="inline-flex items-center gap-1 text-vermillion" title={info.message}>
                          <CheckCircle2 size={12} />
                          {info.message}
                        </span>
                      )}
                      {info?.state === "skipped" && (
                        <span className="text-muted" title={info.message}>
                          {info.message || "已跳過"}
                        </span>
                      )}
                      {info?.state === "error" && (
                        <span className="inline-flex items-center gap-1 text-vermillion" title={info.message}>
                          <AlertTriangle size={12} />
                          失敗
                        </span>
                      )}
                      {(!info || info.state === "idle") && (
                        <span className="text-muted">待機</span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Output mode + timing/style */}
          <div className="rounded-lg border border-border bg-ink/30 p-3">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {(
                [
                  { value: "standalone" as const, title: "獨立彈幕檔 .danmaku.ass" },
                  { value: "merged" as const, title: "合併字幕 .danmaku-merged.ass" },
                  { value: "both" as const, title: "兩者皆產出" },
                ] as const
              ).map((opt) => (
                <label
                  key={opt.value}
                  className={`flex cursor-pointer items-center gap-2 rounded-md border px-2.5 py-2 text-xs ${
                    mode === opt.value
                      ? "border-vermillion bg-vermillion/10 text-paper"
                      : "border-border bg-surface text-muted hover:border-vermillion/50"
                  }`}
                >
                  <input
                    type="radio"
                    name="batch-danmaku-mode"
                    value={opt.value}
                    checked={mode === opt.value}
                    disabled={running}
                    onChange={() => setMode(opt.value)}
                    className="accent-vermillion"
                  />
                  <span>{opt.title}</span>
                </label>
              ))}
            </div>

            {(mode !== "standalone" || hasMkvEpisode) && (
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-2.5 text-xs">
                <span className="text-muted">內封字幕合併偏好：</span>
                <div className={seg} role="radiogroup" aria-label="內封字幕合併偏好">
                  {PREFERRED_SUB_LANG_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      role="radio"
                      aria-checked={preferredSubLang === opt.value}
                      disabled={running || statusLoading}
                      onClick={() => switchPreferredSubLang(opt.value)}
                      className={preferredSubLang === opt.value ? segOn : segOff}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs text-muted">
                <label htmlFor="batch-danmaku-offset">時間軸偏移（秒）：</label>
                <input
                  id="batch-danmaku-offset"
                  type="number"
                  step="0.5"
                  min={-3600}
                  max={3600}
                  value={timeOffsetSec}
                  disabled={running}
                  onChange={(e) => setTimeOffsetSec(Number(e.target.value) || 0)}
                  className={`${control} w-20`}
                />
              </div>
              <button
                type="button"
                onClick={() => setShowStyleControls((v) => !v)}
                className={btnGhost}
              >
                <SlidersHorizontal size={12} />
                彈幕樣式設定
                {showStyleControls ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
              </button>
            </div>

            {showStyleControls && (
              <div className="mt-3 border-t border-border pt-3">
                <DanmakuStylePanel
                  value={styleConfig}
                  onChange={setStyleConfig}
                  disabled={running}
                  compact
                  onSaveGlobalDefaults={async (next) => {
                    const saved = await updateCustomSettings({
                      danmaku_style: normalizeDanmakuStyle(next),
                    });
                    setStyleConfig(normalizeDanmakuStyle(saved.danmaku_style, saved));
                  }}
                />
              </div>
            )}
          </div>

          {progress && (
            <div className="space-y-1">
              <div className="flex items-center justify-between font-mono text-[11px] text-muted">
                <span>進度：{progress.done} / {progress.total}</span>
                <span>{pct}%</span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-ink/60">
                <div
                  className="h-full bg-vermillion transition-all duration-200"
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          )}
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
          <p className="text-[11px] text-muted">
            逐集順序下載（每集間隔 0.75s 防限流）· UTF-8 BOM
          </p>
          <div className="flex gap-2">
            {running ? (
              <button
                type="button"
                onClick={() => abortRef.current?.abort()}
                className={btnGhost}
              >
                <Square size={14} />
                中止
              </button>
            ) : (
              <>
                <button type="button" onClick={onClose} className={btnGhost}>
                  關閉
                </button>
                <button
                  type="button"
                  disabled={checkedCount === 0 || searching || episodesLoading}
                  onClick={handleStart}
                  className={btnPrimary}
                >
                  <Download size={14} />
                  開始批量下載（{checkedCount}）
                </button>
              </>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}

export default BatchDanmakuDialog;
