import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookmarkCheck,
  ChevronDown,
  ChevronUp,
  Download,
  Loader2,
  MessageSquareText,
  RefreshCw,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { customFetch, getCustomSettings, updateCustomSettings } from "../api";
import {
  DEFAULT_DANMAKU_STYLE,
  normalizeDanmakuStyle,
  type DanmakuStyleConfig,
} from "../danmakuStyle";
import { DanmakuStylePanel } from "./DanmakuStylePanel";
import type { Episode } from "../../pages/library/types";
import { btnGhost, btnPrimary, control, seg, segOff, segOn } from "../../pages/library/ui";
import {
  buildDownloadSummary,
  formatDuration,
  formatEmbeddedTrackOption,
  rememberedToSearchItem,
  type DanmakuContextResponse,
  type DanmakuEpisodeItem,
  type DanmakuSource,
  type DownloadResponse,
  type EmbeddedSubTrack,
  type EpisodesResponse,
  type ExistingSubItem,
  type ExistingSubsResponse,
  type OutputMode,
  type PreferredSubLang,
  type SearchResponse,
  type SearchResultItem,
} from "./danmakuShared";

export interface DanmakuDialogProps {
  episode: Episode;
  title: string;
  label?: string;
  folderName?: string;
  seasonName?: string;
  bgmId?: number | null;
  onSuccess?: (message: string) => void;
  onClose: () => void;
}

export function DanmakuDialog({
  episode,
  title,
  label,
  folderName,
  seasonName,
  bgmId,
  onSuccess,
  onClose,
}: DanmakuDialogProps) {
  const [source, setSource] = useState<DanmakuSource>("bilibili");
  const [query, setQuery] = useState(title);
  const [context, setContext] = useState<DanmakuContextResponse | null>(null);
  const [usedRemembered, setUsedRemembered] = useState(false);

  const [searching, setSearching] = useState(false);
  const [searchResults, setSearchResults] = useState<SearchResultItem[]>([]);
  const [searchAttempted, setSearchAttempted] = useState(false);
  const [selectedWork, setSelectedWork] = useState<SearchResultItem | null>(null);

  const [episodesLoading, setEpisodesLoading] = useState(false);
  const [episodes, setEpisodes] = useState<DanmakuEpisodeItem[]>([]);
  const [matchedEpisodeId, setMatchedEpisodeId] = useState<string | null>(null);
  const [selectedEpisodeId, setSelectedEpisodeId] = useState<string | null>(null);
  const [episodeHint, setEpisodeHint] = useState<number | null>(null);

  const [existingSubs, setExistingSubs] = useState<ExistingSubItem[]>([]);
  const [videoStem, setVideoStem] = useState<string>(() => episode.filename.replace(/\.[^.]+$/, ""));
  const [isMkv, setIsMkv] = useState(false);
  const [embeddedTracks, setEmbeddedTracks] = useState<EmbeddedSubTrack[]>([]);
  const [embeddedBestTrack, setEmbeddedBestTrack] = useState<EmbeddedSubTrack | null>(null);
  const [embeddedReason, setEmbeddedReason] = useState<string | null>(null);
  const [preferredSubLang, setPreferredSubLang] = useState<PreferredSubLang>("cht");
  const [subsLoading, setSubsLoading] = useState(false);

  const [mode, setMode] = useState<OutputMode>("standalone");
  const [mergeSelection, setMergeSelection] = useState<string>("");

  const [hasBilibiliCookie, setHasBilibiliCookie] = useState<boolean>(false);
  const [showStyleControls, setShowStyleControls] = useState(false);
  const [styleConfig, setStyleConfig] = useState<DanmakuStyleConfig>(() => ({
    ...DEFAULT_DANMAKU_STYLE,
    blocked_keywords: [],
  }));
  const [timeOffsetSec, setTimeOffsetSec] = useState(0);

  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [brokenCovers, setBrokenCovers] = useState<Record<string, boolean>>({});
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const busy = searching || episodesLoading || downloading;
  const needsMergeTarget = mode === "merged" || mode === "both";

  const loadExistingSubs = useCallback(async () => {
    setSubsLoading(true);
    try {
      const data = await customFetch<ExistingSubsResponse>(
        `/custom/danmaku/existing-subs?rel_path=${encodeURIComponent(episode.rel_path)}`
      );
      if (!mountedRef.current) return;
      const tracks = data.embedded_tracks ?? [];
      setVideoStem(data.video_stem);
      setExistingSubs(data.items);
      setIsMkv(!!data.is_mkv);
      setEmbeddedTracks(tracks);
      setEmbeddedBestTrack(data.embedded_best_track ?? null);
      setEmbeddedReason(data.embedded_reason ?? null);
      if (data.preferred_sub_lang) {
        setPreferredSubLang(data.preferred_sub_lang);
      }

      const isSelectionValid = (sel: string): boolean => {
        if (sel.startsWith("ext:")) {
          const filename = sel.slice(4);
          return data.items.some((item) => item.filename === filename);
        }
        if (sel.startsWith("mkv:")) {
          const idx = Number(sel.slice(4));
          return tracks.some(
            (track) => track.supported && (track.stream_index ?? track.index) === idx
          );
        }
        return false;
      };

      const matchingExt = data.items.find((item) => item.matches_video);
      const bestTrack = data.embedded_best_track;
      const firstSupportedMkv = tracks.find((track) => track.supported);
      const autoSelection = matchingExt
        ? `ext:${matchingExt.filename}`
        : bestTrack && bestTrack.supported
          ? `mkv:${bestTrack.stream_index ?? bestTrack.index}`
          : data.items.length > 0
            ? `ext:${data.items[0].filename}`
            : firstSupportedMkv
              ? `mkv:${firstSupportedMkv.stream_index ?? firstSupportedMkv.index}`
              : "";

      setMergeSelection((prev) => (prev && isSelectionValid(prev) ? prev : autoSelection));
    } catch {
      if (!mountedRef.current) return;
      setExistingSubs([]);
      setEmbeddedTracks([]);
      setEmbeddedBestTrack(null);
      setEmbeddedReason(null);
      setMergeSelection("");
    } finally {
      if (mountedRef.current) setSubsLoading(false);
    }
  }, [episode.rel_path]);

  const loadEpisodes = useCallback(
    async (item: SearchResultItem, opts?: { fromRemembered?: boolean }) => {
      setSelectedWork(item);
      setEpisodesLoading(true);
      setError(null);
      setUsedRemembered(!!opts?.fromRemembered);
      try {
        const params = new URLSearchParams({
          source: item.source,
          id: item.id,
          rel_path: episode.rel_path,
        });
        const data = await customFetch<EpisodesResponse>(`/custom/danmaku/episodes?${params.toString()}`);
        if (!mountedRef.current) return;
        setEpisodes(data.episodes);
        setMatchedEpisodeId(data.matched_episode_id);
        setEpisodeHint(data.episode_hint);
        setSelectedEpisodeId(data.matched_episode_id ?? data.episodes[0]?.episode_id ?? null);
        if (data.warning) setWarning(data.warning);
      } catch (err) {
        if (!mountedRef.current) return;
        setEpisodes([]);
        setSelectedEpisodeId(null);
        setError(err instanceof Error ? err.message : "取得劇集清單失敗");
      } finally {
        if (mountedRef.current) setEpisodesLoading(false);
      }
    },
    [episode.rel_path]
  );

  useEffect(() => {
    let active = true;
    void getCustomSettings()
      .then((cfg) => {
        if (!active) return;
        setHasBilibiliCookie(cfg.has_bilibili_cookie);
        setStyleConfig(normalizeDanmakuStyle(cfg.danmaku_style, cfg));
        if (cfg.preferred_sub_lang) {
          setPreferredSubLang(cfg.preferred_sub_lang);
        }
      })
      .catch(() => {
        // Keep built-in defaults if custom settings endpoint is unavailable.
      });

    void loadExistingSubs();

    const params = new URLSearchParams();
    if (folderName) params.set("folder_name", folderName);
    if (seasonName) params.set("season", seasonName);
    if (bgmId) params.set("bgm_id", String(bgmId));
    if (title.trim()) params.set("title", title.trim());

    void customFetch<DanmakuContextResponse>(`/custom/danmaku/context?${params.toString()}`)
      .then((ctx) => {
        if (!active) return;
        setContext(ctx);
        const lastSrc = ctx.remembered?.last_source;
        const entry = lastSrc ? ctx.remembered?.sources?.[lastSrc] : undefined;
        if (lastSrc && entry) {
          const item = rememberedToSearchItem(entry);
          setSource(lastSrc);
          setQuery(entry.title || (lastSrc === "bahamut" ? ctx.taiwan_title || title : title));
          setSearchResults([item]);
          void loadEpisodes(item, { fromRemembered: true });
        }
      })
      .catch(() => {
        // Fallback to raw title if context lookup fails.
      });

    return () => {
      active = false;
    };
  }, [bgmId, folderName, loadEpisodes, loadExistingSubs, seasonName, title]);

  const switchSource = (next: DanmakuSource) => {
    if (next === source || downloading) return;
    setSource(next);
    setSearchResults([]);
    setSearchAttempted(false);
    setSelectedWork(null);
    setEpisodes([]);
    setMatchedEpisodeId(null);
    setSelectedEpisodeId(null);
    setError(null);
    setWarning(null);
    setUsedRemembered(false);

    const rememberedEntry = context?.remembered?.sources?.[next];
    if (rememberedEntry) {
      const item = rememberedToSearchItem(rememberedEntry);
      setQuery(rememberedEntry.title || (next === "bahamut" ? context?.taiwan_title || title : title));
      setSearchResults([item]);
      void loadEpisodes(item, { fromRemembered: true });
      return;
    }

    if (next === "bahamut") {
      setQuery(context?.taiwan_title || title);
    } else {
      setQuery(title);
    }
  };

  const runSearch = async (searchText: string, includeFallbackQueries: boolean) => {
    const trimmed = searchText.trim();
    if (!trimmed || busy) return;
    setSearching(true);
    setSearchAttempted(true);
    setError(null);
    setWarning(null);
    setSelectedWork(null);
    setEpisodes([]);
    setSelectedEpisodeId(null);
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
        await loadEpisodes(data.items[0]);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setSearchResults([]);
      setError(err instanceof Error ? err.message : "搜尋彈幕來源失敗");
    } finally {
      if (mountedRef.current) setSearching(false);
    }
  };

  const handleSearch = (event?: React.FormEvent) => {
    event?.preventDefault();
    const isPrefilled =
      source === "bahamut" &&
      query.trim().toLowerCase() === (context?.taiwan_title || title).trim().toLowerCase();
    void runSearch(query, isPrefilled);
  };

  const selectedEpisodeObj = useMemo(
    () => episodes.find((item) => item.episode_id === selectedEpisodeId) ?? null,
    [episodes, selectedEpisodeId]
  );

  const hasSupportedEmbeddedTrack = useMemo(
    () => embeddedTracks.some((track) => track.supported),
    [embeddedTracks]
  );

  const hasSelectableMergeSource = existingSubs.length > 0 || hasSupportedEmbeddedTrack;

  const selectedExternalSub = mergeSelection.startsWith("ext:") ? mergeSelection.slice(4) : null;
  const selectedEmbeddedTrack = useMemo(() => {
    if (!mergeSelection.startsWith("mkv:")) return null;
    const idx = Number(mergeSelection.slice(4));
    return (
      embeddedTracks.find((track) => (track.stream_index ?? track.index) === idx) ??
      (embeddedBestTrack && (embeddedBestTrack.stream_index ?? embeddedBestTrack.index) === idx
        ? embeddedBestTrack
        : null)
    );
  }, [embeddedBestTrack, embeddedTracks, mergeSelection]);

  const canDownload = !busy && !!selectedEpisodeId;

  const handleDownload = async () => {
    if (!canDownload || !selectedEpisodeId) return;
    setDownloading(true);
    setError(null);
    try {
      const normalizedStyle = normalizeDanmakuStyle(styleConfig);
      const payload: Record<string, unknown> = {
        rel_path: episode.rel_path,
        source,
        episode_id: selectedEpisodeId,
        mode,
        preferred_sub_lang: preferredSubLang,
        danmaku_style: normalizedStyle,
        time_offset_sec: timeOffsetSec,
      };
      if (needsMergeTarget) {
        if (mergeSelection.startsWith("ext:") && mergeSelection.length > 4) {
          payload.merge_target_sub = mergeSelection.slice(4);
        } else if (mergeSelection.startsWith("mkv:") && mergeSelection.length > 4) {
          const trackIdx = Number(mergeSelection.slice(4));
          if (Number.isInteger(trackIdx) && trackIdx >= 0) {
            payload.embedded_track_index = trackIdx;
          }
        }
      }
      if (bgmId) payload.bgm_id = bgmId;
      if (seasonName) payload.season = seasonName;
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
      });
      if (!mountedRef.current) return;
      onSuccess?.(buildDownloadSummary(res));
      onClose();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(err instanceof Error ? err.message : "彈幕下載失敗");
    } finally {
      if (mountedRef.current) setDownloading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/75 p-4">
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="danmaku-dialog-title"
        className="flex max-h-[92vh] w-full max-w-4xl flex-col rounded-xl border border-border bg-surface p-5 text-paper shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="danmaku-dialog-title" className="flex items-center gap-2 text-lg font-medium">
              <MessageSquareText size={18} className="text-vermillion" />
              下載並產生彈幕 ASS
            </h2>
            <p className="mt-1 truncate text-xs text-muted">
              {label ? `${label} · ` : ""}
              {episode.filename}
            </p>
          </div>
          <button
            type="button"
            aria-label="關閉彈幕視窗"
            disabled={downloading}
            onClick={onClose}
            className={btnGhost}
          >
            <X size={16} />
          </button>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
          <div className={seg} role="tablist" aria-label="彈幕來源">
            <button
              type="button"
              role="tab"
              aria-selected={source === "bilibili"}
              disabled={downloading}
              onClick={() => switchSource("bilibili")}
              className={source === "bilibili" ? segOn : segOff}
            >
              Bilibili
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={source === "bahamut"}
              disabled={downloading}
              onClick={() => switchSource("bahamut")}
              className={source === "bahamut" ? segOn : segOff}
            >
              巴哈姆特動畫瘋
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {usedRemembered && (
              <span className="inline-flex items-center gap-1 rounded border border-vermillion/40 bg-vermillion/10 px-2 py-0.5 text-[11px] text-vermillion">
                <BookmarkCheck size={12} />
                已載入上次對應作品
              </span>
            )}
            {source === "bilibili" && (
              <span className="text-[11px] text-muted">
                {hasBilibiliCookie
                  ? "已套用自訂 Bilibili Cookie"
                  : "未設定 Cookie（如遇 -412 風控可直接貼上 ep/ss/BV 連結）"}
              </span>
            )}
          </div>
        </div>

        <form className="mt-3 flex flex-wrap gap-2" onSubmit={handleSearch}>
          <input
            aria-label="彈幕搜尋關鍵字或連結"
            value={query}
            disabled={busy}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={
              source === "bilibili"
                ? "輸入關鍵字，或貼上 ep12345 / ss12345 / BV... / 連結"
                : "輸入台灣譯名／關鍵字，或貼上動畫瘋連結 / sn 編號"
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
                title={`來源：${cand.label}`}
                className="rounded-full border border-border bg-ink/40 px-2.5 py-0.5 text-[11px] text-paper transition-colors hover:border-vermillion hover:text-vermillion"
              >
                {cand.query}
                <span className="ml-1 text-[10px] text-muted">({cand.label})</span>
              </button>
            ))}
          </div>
        )}

        <div className="mt-3 min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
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

          {searchResults.length > 0 && (
            <div>
              <p className="mb-1.5 text-xs font-medium text-muted">
                搜尋結果（共 {searchResults.length} 項，點選載入分集）
              </p>
              <div className="grid max-h-44 grid-cols-1 gap-2 overflow-y-auto sm:grid-cols-2">
                {searchResults.map((item) => {
                  const active = selectedWork?.id === item.id;
                  return (
                    <button
                      key={`${item.source}:${item.id}`}
                      type="button"
                      disabled={busy}
                      onClick={() => void loadEpisodes(item)}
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
                          className="h-12 w-9 shrink-0 rounded object-cover"
                        />
                      )}
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-medium text-paper">{item.title}</p>
                        <p className="mt-0.5 truncate text-[11px] text-muted">
                          {item.subtitle || item.id}
                          {item.episode_count ? ` · ${item.episode_count} 集` : ""}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {searchAttempted && !searching && searchResults.length === 0 && !error && (
            <p className="text-xs text-muted">
              未找到相符結果，可點擊上方候選譯名、簡化關鍵字，或直接貼上番劇連結／ID。
            </p>
          )}

          {episodesLoading && (
            <p className="flex items-center gap-2 text-xs text-muted">
              <Loader2 size={14} className="animate-spin text-vermillion" />
              正在載入分集清單…
            </p>
          )}

          {episodes.length > 0 && (
            <div>
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-medium text-muted">
                  選擇對應分集（共 {episodes.length} 集
                  {episodeHint != null ? ` · 本地辨識第 ${episodeHint} 集` : ""}）
                </p>
                {selectedEpisodeObj && (
                  <span className="truncate font-mono text-[11px] text-vermillion">
                    已選：{selectedEpisodeObj.title}
                    {selectedEpisodeObj.long_title ? ` - ${selectedEpisodeObj.long_title}` : ""}
                  </span>
                )}
              </div>
              <div className="grid max-h-44 grid-cols-2 gap-1.5 overflow-y-auto rounded-lg border border-border bg-ink/40 p-2 sm:grid-cols-3 md:grid-cols-4">
                {episodes.map((ep) => {
                  const isSelected = ep.episode_id === selectedEpisodeId;
                  const isAutoMatched = ep.episode_id === matchedEpisodeId;
                  const dur = formatDuration(ep.duration_sec);
                  return (
                    <button
                      key={ep.episode_id}
                      type="button"
                      disabled={downloading}
                      onClick={() => setSelectedEpisodeId(ep.episode_id)}
                      className={`flex flex-col rounded-md border px-2 py-1.5 text-left text-xs transition-colors ${
                        isSelected
                          ? "border-vermillion bg-vermillion/15 text-paper"
                          : "border-border bg-surface text-muted hover:border-vermillion/60 hover:text-paper"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="truncate font-medium">{ep.title}</span>
                        {isAutoMatched && (
                          <span className="shrink-0 rounded bg-vermillion px-1 py-0.5 text-[10px] font-medium text-ink">
                            自動匹配
                          </span>
                        )}
                      </div>
                      {(ep.long_title || dur || ep.badge) && (
                        <span className="mt-0.5 truncate text-[10px] text-muted">
                          {[ep.long_title, dur, ep.badge].filter(Boolean).join(" · ")}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Output mode & non-destructive merge picker */}
          <div className="rounded-lg border border-border bg-ink/30 p-3">
            <p className="text-xs font-medium text-paper">輸出模式</p>
            <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
              {(
                [
                  {
                    value: "standalone" as const,
                    title: "獨立彈幕檔 .danmaku.ass",
                    desc: "PotPlayer / 通用播放器",
                  },
                  {
                    value: "merged" as const,
                    title: "額外合併字幕 .danmaku-merged.ass",
                    desc: "支援外掛 .ass 與 MKV 內封中文軌",
                  },
                  {
                    value: "both" as const,
                    title: "兩者皆產出",
                    desc: "同時產生獨立檔與合併檔",
                  },
                ] as const
              ).map((opt) => (
                <label
                  key={opt.value}
                  className={`flex cursor-pointer items-start gap-2 rounded-md border p-2.5 text-xs transition-colors ${
                    mode === opt.value
                      ? "border-vermillion bg-vermillion/10 text-paper"
                      : "border-border bg-surface text-muted hover:border-vermillion/50"
                  }`}
                >
                  <input
                    type="radio"
                    name="danmaku-output-mode"
                    value={opt.value}
                    checked={mode === opt.value}
                    disabled={downloading}
                    onChange={() => setMode(opt.value)}
                    className="mt-0.5 accent-vermillion"
                  />
                  <div className="min-w-0">
                    <div className="font-medium text-paper">{opt.title}</div>
                    <div className="mt-0.5 text-[11px] text-muted">{opt.desc}</div>
                  </div>
                </label>
              ))}
            </div>

            {needsMergeTarget && (
              <div className="mt-3 border-t border-border pt-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label htmlFor="danmaku-merge-sub" className="text-xs text-muted">
                    合併來源字幕：
                  </label>
                  <button
                    type="button"
                    disabled={subsLoading || downloading}
                    onClick={() => void loadExistingSubs()}
                    className={btnGhost}
                  >
                    <RefreshCw size={12} className={subsLoading ? "animate-spin" : ""} />
                    重新掃描字幕
                  </button>
                </div>
                {hasSelectableMergeSource ? (
                  <>
                    <select
                      id="danmaku-merge-sub"
                      value={mergeSelection}
                      disabled={downloading}
                      onChange={(event) => setMergeSelection(event.target.value)}
                      className={`${control} mt-2 w-full`}
                    >
                      {existingSubs.map((sub) => (
                        <option key={`ext:${sub.filename}`} value={`ext:${sub.filename}`}>
                          外掛 .ass · {sub.filename}
                          {sub.matches_video ? "（匹配本集）" : ""}
                        </option>
                      ))}
                      {embeddedTracks.map((track) => {
                        const idx = track.stream_index ?? track.index;
                        return (
                          <option
                            key={`mkv:${idx}`}
                            value={`mkv:${idx}`}
                            disabled={!track.supported}
                          >
                            {formatEmbeddedTrackOption(track)}
                          </option>
                        );
                      })}
                    </select>
                    {selectedExternalSub ? (
                      <p className="mt-1.5 text-[11px] text-muted">
                        安全保護：原對話字幕「{selectedExternalSub}」絕不會被修改或覆寫，合併結果將另存為{" "}
                        <span className="font-mono text-paper">{videoStem}.danmaku-merged.ass</span>。
                      </p>
                    ) : selectedEmbeddedTrack ? (
                      <p className="mt-1.5 text-[11px] text-muted">
                        安全保護：將抽取「{formatEmbeddedTrackOption(selectedEmbeddedTrack)}」並與彈幕非破壞性合併為{" "}
                        <span className="font-mono text-paper">{videoStem}.danmaku-merged.ass</span>，原影片不會被改動。
                      </p>
                    ) : (
                      <p className="mt-1.5 text-[11px] text-muted">
                        合併結果將另存為{" "}
                        <span className="font-mono text-paper">{videoStem}.danmaku-merged.ass</span>，原字幕與原影片不會被改動。
                      </p>
                    )}
                  </>
                ) : (
                  <div className="mt-2 space-y-1.5 text-xs text-muted">
                    <p>
                      未找到可用的外掛 .ass 或 MKV 文字內封字幕
                      {embeddedReason ? `（${embeddedReason}）` : ""}
                      ，若繼續將自動退回產生獨立彈幕檔{" "}
                      <span className="font-mono text-paper">{videoStem}.danmaku.ass</span>。
                    </p>
                    {isMkv && embeddedTracks.length > 0 && (
                      <ul className="space-y-0.5 rounded-md border border-border bg-surface/70 px-2.5 py-1.5 text-[11px]">
                        {embeddedTracks.map((track) => {
                          const idx = track.stream_index ?? track.index;
                          return (
                            <li key={`unsupported:${idx}`}>
                              {formatEmbeddedTrackOption(track)}
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Timing offset + collapsible style settings */}
          <div className="rounded-lg border border-border bg-ink/30 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor="danmaku-offset" className="text-xs text-muted">
                  時間軸偏移（秒）：
                </label>
                <input
                  id="danmaku-offset"
                  type="number"
                  step="0.5"
                  min={-3600}
                  max={3600}
                  value={timeOffsetSec}
                  disabled={downloading}
                  onChange={(event) => setTimeOffsetSec(Number(event.target.value) || 0)}
                  className={`${control} w-24`}
                />
                <div className="flex flex-wrap gap-1">
                  {[-2, -1, 0, 1, 2].map((delta) => (
                    <button
                      key={delta}
                      type="button"
                      disabled={downloading}
                      onClick={() => setTimeOffsetSec(delta)}
                      className={`rounded border px-1.5 py-0.5 font-mono text-[11px] transition-colors ${
                        timeOffsetSec === delta
                          ? "border-vermillion bg-vermillion text-ink"
                          : "border-border bg-surface text-muted hover:border-vermillion"
                      }`}
                    >
                      {delta > 0 ? `+${delta}s` : `${delta}s`}
                    </button>
                  ))}
                </div>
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
                  disabled={downloading}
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
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
          <p className="text-[11px] text-muted">
            UTF-8 BOM · PotPlayer 播放 MKV 合併字幕請開啟「優先載入外部字幕」
          </p>
          <div className="flex gap-2">
            <button type="button" disabled={downloading} onClick={onClose} className={btnGhost}>
              關閉
            </button>
            <button
              type="button"
              disabled={!canDownload}
              onClick={() => void handleDownload()}
              className={btnPrimary}
            >
              {downloading ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              {downloading ? "正在下載並產生…" : "下載並產生 ASS"}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}

export default DanmakuDialog;
