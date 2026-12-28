import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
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
import { customFetch, getCustomSettings } from "../api";
import type { Episode } from "../../pages/library/types";
import { btnGhost, btnPrimary, control, seg, segOff, segOn } from "../../pages/library/ui";

type DanmakuSource = "bilibili" | "bahamut";
type OutputMode = "standalone" | "merged" | "both";

interface SearchResultItem {
  source: DanmakuSource;
  id: string;
  title: string;
  cover: string | null;
  episode_count: number | null;
  subtitle: string | null;
  direct: boolean;
}

interface SearchResponse {
  source: DanmakuSource;
  items: SearchResultItem[];
  warning?: string | null;
}

interface DanmakuEpisodeItem {
  episode_id: string;
  ep_id?: string | null;
  index: string;
  title: string;
  long_title: string;
  badge?: string;
  episode_num: number | null;
  duration_sec: number | null;
}

interface EpisodesResponse {
  source: DanmakuSource;
  id: string;
  title: string;
  episodes: DanmakuEpisodeItem[];
  episode_hint: number | null;
  matched_episode_id: string | null;
  warning?: string | null;
}

interface ExistingSubItem {
  filename: string;
  matches_video: boolean;
  size_bytes: number;
}

interface ExistingSubsResponse {
  video_filename: string;
  video_stem: string;
  items: ExistingSubItem[];
}

interface DownloadResultFile {
  kind: "standalone" | "merged";
  filename: string;
  merged_from?: string;
  play_res?: string;
}

interface DownloadResponse {
  source: DanmakuSource;
  episode_id: string;
  mode: OutputMode;
  total_fetched: number;
  rendered_count: number;
  files: DownloadResultFile[];
  warning?: string | null;
}

export interface DanmakuDialogProps {
  episode: Episode;
  title: string;
  label?: string;
  onClose: () => void;
}

function formatDuration(sec: number | null): string | null {
  if (sec == null || !Number.isFinite(sec) || sec <= 0) return null;
  const total = Math.round(sec);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function DanmakuDialog({ episode, title, label, onClose }: DanmakuDialogProps) {
  const [source, setSource] = useState<DanmakuSource>("bilibili");
  const [query, setQuery] = useState(title);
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
  const [subsLoading, setSubsLoading] = useState(false);

  const [mode, setMode] = useState<OutputMode>("standalone");
  const [mergeTargetSub, setMergeTargetSub] = useState<string>("");

  const [hasBilibiliCookie, setHasBilibiliCookie] = useState<boolean>(false);
  const [showStyleControls, setShowStyleControls] = useState(false);
  const [fontName, setFontName] = useState("Microsoft YaHei");
  const [fontSize, setFontSize] = useState(36);
  const [opacity, setOpacity] = useState(0.8);
  const [areaRatio, setAreaRatio] = useState(0.75);
  const [scrollDurationSec, setScrollDurationSec] = useState(10);
  const [maxDensity, setMaxDensity] = useState(0);
  const [timeOffsetSec, setTimeOffsetSec] = useState(0);

  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [result, setResult] = useState<DownloadResponse | null>(null);
  const [brokenCovers, setBrokenCovers] = useState<Record<string, boolean>>({});

  const busy = searching || episodesLoading || downloading;
  const needsMergeTarget = mode === "merged" || mode === "both";

  const loadExistingSubs = useCallback(async () => {
    setSubsLoading(true);
    try {
      const data = await customFetch<ExistingSubsResponse>(
        `/custom/danmaku/existing-subs?rel_path=${encodeURIComponent(episode.rel_path)}`
      );
      setVideoStem(data.video_stem);
      setExistingSubs(data.items);
      if (data.items.length > 0) {
        const preferred = data.items.find((item) => item.matches_video) ?? data.items[0];
        setMergeTargetSub((prev) =>
          prev && data.items.some((item) => item.filename === prev) ? prev : preferred.filename
        );
      } else {
        setMergeTargetSub("");
      }
    } catch {
      setExistingSubs([]);
    } finally {
      setSubsLoading(false);
    }
  }, [episode.rel_path]);

  useEffect(() => {
    let active = true;
    void getCustomSettings()
      .then((cfg) => {
        if (!active) return;
        setHasBilibiliCookie(cfg.has_bilibili_cookie);
        setFontName(cfg.danmaku_font);
        setFontSize(cfg.danmaku_font_size);
        setOpacity(cfg.danmaku_opacity);
        setAreaRatio(cfg.danmaku_area);
        setScrollDurationSec(cfg.danmaku_speed_sec);
        setMaxDensity(cfg.danmaku_max_density);
      })
      .catch(() => {
        // Keep built-in defaults if custom settings endpoint is unavailable.
      });
    void loadExistingSubs();
    return () => {
      active = false;
    };
  }, [loadExistingSubs]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !downloading) onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [downloading, onClose]);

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
    setResult(null);
  };

  const loadEpisodes = async (item: SearchResultItem) => {
    setSelectedWork(item);
    setEpisodesLoading(true);
    setError(null);
    setResult(null);
    try {
      const params = new URLSearchParams({
        source: item.source,
        id: item.id,
        rel_path: episode.rel_path,
      });
      const data = await customFetch<EpisodesResponse>(`/custom/danmaku/episodes?${params.toString()}`);
      setEpisodes(data.episodes);
      setMatchedEpisodeId(data.matched_episode_id);
      setEpisodeHint(data.episode_hint);
      setSelectedEpisodeId(data.matched_episode_id ?? data.episodes[0]?.episode_id ?? null);
      if (data.warning) setWarning(data.warning);
    } catch (err) {
      setEpisodes([]);
      setSelectedEpisodeId(null);
      setError(err instanceof Error ? err.message : "取得劇集清單失敗");
    } finally {
      setEpisodesLoading(false);
    }
  };

  const handleSearch = async (event?: React.FormEvent) => {
    event?.preventDefault();
    const trimmed = query.trim();
    if (!trimmed || busy) return;
    setSearching(true);
    setSearchAttempted(true);
    setError(null);
    setWarning(null);
    setResult(null);
    setSelectedWork(null);
    setEpisodes([]);
    setSelectedEpisodeId(null);
    try {
      const data = await customFetch<SearchResponse>("/custom/danmaku/search", {
        method: "POST",
        body: JSON.stringify({ source, query: trimmed }),
      });
      setSearchResults(data.items);
      if (data.warning) setWarning(data.warning);
      if (data.items.length === 1 && data.items[0].direct) {
        await loadEpisodes(data.items[0]);
      }
    } catch (err) {
      setSearchResults([]);
      setError(err instanceof Error ? err.message : "搜尋彈幕來源失敗");
    } finally {
      setSearching(false);
    }
  };

  const selectedEpisodeObj = useMemo(
    () => episodes.find((item) => item.episode_id === selectedEpisodeId) ?? null,
    [episodes, selectedEpisodeId]
  );

  const canDownload =
    !busy &&
    !!selectedEpisodeId &&
    (!needsMergeTarget || (existingSubs.length > 0 && !!mergeTargetSub));

  const handleDownload = async () => {
    if (!canDownload || !selectedEpisodeId) return;
    setDownloading(true);
    setError(null);
    setResult(null);
    try {
      const payload: Record<string, unknown> = {
        rel_path: episode.rel_path,
        source,
        episode_id: selectedEpisodeId,
        mode,
        font_name: fontName.trim() || "Microsoft YaHei",
        font_size: fontSize,
        opacity,
        area_ratio: areaRatio,
        scroll_duration_sec: scrollDurationSec,
        max_density: maxDensity,
        time_offset_sec: timeOffsetSec,
      };
      if (needsMergeTarget) {
        payload.merge_target_sub = mergeTargetSub;
      }
      const res = await customFetch<DownloadResponse>("/custom/danmaku/download", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setResult(res);
      if (res.warning) setWarning(res.warning);
    } catch (err) {
      setError(err instanceof Error ? err.message : "彈幕下載失敗");
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/75 p-4"
      onClick={() => !downloading && onClose()}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="danmaku-dialog-title"
        className="flex max-h-[92vh] w-full max-w-4xl flex-col rounded-xl border border-border bg-surface p-5 text-paper shadow-2xl"
        onClick={(event) => event.stopPropagation()}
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
          {source === "bilibili" && (
            <span className="text-[11px] text-muted">
              {hasBilibiliCookie
                ? "已套用自訂 Bilibili Cookie"
                : "未設定 Cookie（如遇 -412 風控可直接貼上 ep/ss/BV 連結）"}
            </span>
          )}
        </div>

        <form className="mt-3 flex flex-wrap gap-2" onSubmit={(e) => void handleSearch(e)}>
          <input
            aria-label="彈幕搜尋關鍵字或連結"
            value={query}
            disabled={busy}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={
              source === "bilibili"
                ? "輸入關鍵字，或貼上 ep12345 / ss12345 / BV... / 連結"
                : "輸入關鍵字，或貼上動畫瘋連結 / sn 編號"
            }
            className={`${control} min-w-56 flex-1`}
          />
          <button type="submit" disabled={busy || !query.trim()} className={btnPrimary}>
            {searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
            搜尋
          </button>
        </form>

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
              未找到相符結果，可嘗試簡化關鍵字或直接貼上番劇連結／ID。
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
                    desc: "推薦內建 mpv，保留原字幕不覆寫",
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
                    選擇要合併的原對話字幕（.ass）：
                  </label>
                  <button
                    type="button"
                    disabled={subsLoading || downloading}
                    onClick={() => void loadExistingSubs()}
                    className={btnGhost}
                  >
                    <RefreshCw size={12} className={subsLoading ? "animate-spin" : ""} />
                    重新掃描同目錄字幕
                  </button>
                </div>
                {existingSubs.length > 0 ? (
                  <>
                    <select
                      id="danmaku-merge-sub"
                      value={mergeTargetSub}
                      disabled={downloading}
                      onChange={(event) => setMergeTargetSub(event.target.value)}
                      className={`${control} mt-2 w-full`}
                    >
                      {existingSubs.map((sub) => (
                        <option key={sub.filename} value={sub.filename}>
                          {sub.filename}
                          {sub.matches_video ? "（匹配本集）" : ""}
                        </option>
                      ))}
                    </select>
                    <p className="mt-1.5 text-[11px] text-muted">
                      安全保護：原對話字幕「{mergeTargetSub}」絕不會被修改或覆寫，合併結果將另存為{" "}
                      <span className="font-mono text-paper">{videoStem}.danmaku-merged.ass</span>。
                    </p>
                  </>
                ) : (
                  <p className="mt-2 text-xs text-vermillion">
                    同目錄找不到可合併的原 .ass 對話字幕，請先下載字幕或切換為「獨立彈幕檔」。
                  </p>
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
              <div className="mt-3 grid grid-cols-1 gap-3 border-t border-border pt-3 text-xs sm:grid-cols-2 md:grid-cols-3">
                <label className="flex flex-col gap-1 text-muted">
                  字體名稱
                  <input
                    value={fontName}
                    disabled={downloading}
                    onChange={(event) => setFontName(event.target.value)}
                    className={control}
                  />
                </label>
                <label className="flex flex-col gap-1 text-muted">
                  字號（1080p 基準：{fontSize}px）
                  <input
                    type="number"
                    min={12}
                    max={120}
                    value={fontSize}
                    disabled={downloading}
                    onChange={(event) =>
                      setFontSize(Math.min(120, Math.max(12, Number(event.target.value) || 36)))
                    }
                    className={control}
                  />
                </label>
                <label className="flex flex-col gap-1 text-muted">
                  滾動時間（秒：{scrollDurationSec}s）
                  <input
                    type="number"
                    step="0.5"
                    min={2}
                    max={30}
                    value={scrollDurationSec}
                    disabled={downloading}
                    onChange={(event) =>
                      setScrollDurationSec(
                        Math.min(30, Math.max(2, Number(event.target.value) || 10))
                      )
                    }
                    className={control}
                  />
                </label>
                <label className="flex flex-col gap-1 text-muted">
                  不透明度（{Math.round(opacity * 100)}%）
                  <input
                    type="range"
                    min={0.1}
                    max={1}
                    step={0.05}
                    value={opacity}
                    disabled={downloading}
                    onChange={(event) => setOpacity(Number(event.target.value))}
                    className="accent-vermillion"
                  />
                </label>
                <label className="flex flex-col gap-1 text-muted">
                  畫面覆蓋比例（{Math.round(areaRatio * 100)}%）
                  <input
                    type="range"
                    min={0.25}
                    max={1}
                    step={0.05}
                    value={areaRatio}
                    disabled={downloading}
                    onChange={(event) => setAreaRatio(Number(event.target.value))}
                    className="accent-vermillion"
                  />
                </label>
                <label className="flex flex-col gap-1 text-muted">
                  同秒密度上限（0 = 不限）
                  <input
                    type="number"
                    min={0}
                    max={200}
                    value={maxDensity}
                    disabled={downloading}
                    onChange={(event) =>
                      setMaxDensity(Math.min(200, Math.max(0, Number(event.target.value) || 0)))
                    }
                    className={control}
                  />
                </label>
              </div>
            )}
          </div>

          {result && (
            <div
              role="status"
              className="rounded-lg border border-vermillion/40 bg-vermillion/10 p-3 text-xs text-paper"
            >
              <div className="flex items-center gap-1.5 font-medium text-vermillion">
                <CheckCircle2 size={14} />
                彈幕產生成功（抓取 {result.total_fetched} 條，寫入 {result.rendered_count} 條）
              </div>
              <ul className="mt-1.5 space-y-1 font-mono text-[11px] text-paper/90">
                {result.files.map((f) => (
                  <li key={`${f.kind}:${f.filename}`} className="break-all">
                    • {f.filename}
                    {f.merged_from ? `（非破壞性合併自 ${f.merged_from}，原檔未變動）` : ""}
                    {f.play_res ? ` [${f.play_res}]` : ""}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
          <p className="text-[11px] text-muted">
            輸出編碼：UTF-8 BOM（相容 PotPlayer / 內建 mpv）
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
