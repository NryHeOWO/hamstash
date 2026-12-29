import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  DownloadCloud,
  Film,
  Flame,
  HardDrive,
  LibraryBig,
  PlayCircle,
  RefreshCw,
  Rss,
  Sparkles,
} from "lucide-react";
import { customFetch, type LibraryJumpTarget } from "../api";
import { proxiedImageUrl } from "../../utils/proxiedImage";
import {
  DailyTrendChart,
  HorizontalBarList,
  WatchStatusDonut,
  type DailyTrendPoint,
  type NamedCount,
  type WatchStatusDistribution,
} from "../components/DashboardCharts";

interface DashboardOverview {
  total_anime: number;
  bound_anime: number;
  unbound_anime: number;
  standalone_movies: number;
  total_episodes: number;
  watched_episodes: number;
  unwatched_episodes: number;
  completion_rate: number;
  total_size_bytes: number;
  active_subscriptions: number;
  completed_season_subscriptions: number;
  rss_error_subscriptions: number;
  total_download_tasks: number;
  meta_resolved_count: number;
  meta_coverage_rate: number;
}

interface RecentWatchedItem {
  folder_name: string;
  display_title: string;
  bgm_id: number | null;
  cover_url: string | null;
  filename: string;
  last_watched_filename?: string;
  last_watched_label?: string;
  watched_episode_count?: number;
  total_episodes?: number | null;
  is_completed?: boolean;
  watched_at: string | null;
}

interface ContinueWatchingItem {
  folder_name: string;
  display_title: string;
  bgm_id: number | null;
  cover_url: string | null;
  watched_episode_count: number;
  episode_file_count: number;
  progress_percent: number;
  next_season?: string | null;
  next_episode_filename?: string | null;
  next_episode_rel_path?: string | null;
}

interface DashboardSummary {
  overview: DashboardOverview;
  watch_status_distribution: WatchStatusDistribution;
  daily_watch_trend: DailyTrendPoint[];
  watched_last_7_days: number;
  watched_last_30_days: number;
  current_streak_days: number;
  recent_watched: RecentWatchedItem[];
  continue_watching: ContinueWatchingItem[];
  top_genres: NamedCount[];
  top_studios: NamedCount[];
  content_ratings: NamedCount[];
  recent_rss_matches: {
    added: number;
    failed: number;
    skipped: number;
  };
}

interface DashboardPageProps {
  onSelectAnime?: (bgmId: number) => void;
  onOpenLibrary?: () => void;
  onOpenLibraryItem?: (target: LibraryJumpTarget) => void;
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value >= 100 || unitIndex === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[unitIndex]}`;
}

function formatRelativeTime(iso: string | null): string {
  if (!iso) return "未知時間";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  const diffMin = Math.floor((Date.now() - ts) / 60000);
  if (diffMin < 1) return "剛剛";
  if (diffMin < 60) return `${diffMin} 分鐘前`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return `${diffHour} 小時前`;
  const diffDay = Math.floor(diffHour / 24);
  if (diffDay < 30) return `${diffDay} 天前`;
  return new Date(ts).toLocaleDateString();
}

function KpiCard({
  label,
  value,
  sub,
  icon: Icon,
  accent = false,
}: {
  label: string;
  value: string;
  sub: string;
  icon: typeof LibraryBig;
  accent?: boolean;
}) {
  return (
    <div className="rounded-xl border border-border bg-surface p-4 transition-colors hover:bg-surface-hover/50">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted">{label}</span>
        <span
          className={`flex h-7 w-7 items-center justify-center rounded-lg ${
            accent ? "bg-vermillion/15 text-vermillion" : "bg-surface-hover text-gold"
          }`}
        >
          <Icon size={15} strokeWidth={1.9} />
        </span>
      </div>
      <div className="mt-2 font-display text-2xl font-semibold tracking-tight text-paper">{value}</div>
      <div className="mt-1 truncate text-[11px] text-muted" title={sub}>
        {sub}
      </div>
    </div>
  );
}

function CoverThumb({ coverUrl, title, className }: { coverUrl: string | null; title: string; className: string }) {
  const src = proxiedImageUrl(coverUrl);
  if (!src) {
    return (
      <div className={`flex items-center justify-center bg-surface-hover text-muted ${className}`}>
        <Film size={18} strokeWidth={1.6} />
      </div>
    );
  }
  return <img src={src} alt={title} loading="lazy" className={`object-cover ${className}`} />;
}

export default function DashboardPage({ onOpenLibrary, onOpenLibraryItem }: DashboardPageProps) {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadSummary = useCallback(async (isRefresh = false) => {
    if (isRefresh) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      const summary = await customFetch<DashboardSummary>("/custom/dashboard/summary");
      setData(summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : "載入統計資料失敗");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary(false);
  }, [loadSummary]);

  if (loading && !data) {
    return (
      <div className="mx-auto max-w-6xl space-y-5 p-6">
        <div className="flex items-center justify-between">
          <div className="h-7 w-40 animate-pulse rounded-md bg-surface" />
          <div className="h-9 w-24 animate-pulse rounded-md bg-surface" />
        </div>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, idx) => (
            <div key={idx} className="h-28 animate-pulse rounded-xl border border-border bg-surface" />
          ))}
        </div>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="h-56 animate-pulse rounded-xl border border-border bg-surface lg:col-span-2" />
          <div className="h-56 animate-pulse rounded-xl border border-border bg-surface" />
        </div>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <div className="max-w-md rounded-xl border border-border bg-surface p-6 text-center">
          <AlertTriangle className="mx-auto text-vermillion" size={28} />
          <h2 className="mt-3 font-display text-lg font-semibold text-paper">無法載入概覽儀表板</h2>
          <p className="mt-1.5 text-xs text-muted">{error}</p>
          <button
            onClick={() => void loadSummary(false)}
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-vermillion px-4 py-2 text-xs font-medium text-ink transition-opacity hover:opacity-90"
          >
            <RefreshCw size={14} />
            重試
          </button>
        </div>
      </div>
    );
  }

  if (!data) return null;

  const { overview } = data;
  const isEmptyLibrary =
    overview.total_anime === 0 &&
    overview.standalone_movies === 0 &&
    data.recent_watched.length === 0;

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold tracking-tight text-paper">概覽儀表板</h1>
          <p className="mt-0.5 text-xs text-muted">
            媒體庫收藏、觀看節奏與訂閱健康狀態（唯讀快照）
          </p>
        </div>
        <button
          onClick={() => void loadSummary(true)}
          disabled={refreshing}
          className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-paper transition-colors hover:bg-surface-hover disabled:opacity-60"
        >
          <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} />
          重新整理
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-xs text-vermillion">
          <AlertTriangle size={14} />
          <span>重新整理失敗：{error}</span>
        </div>
      )}

      {isEmptyLibrary && (
        <div className="rounded-xl border border-dashed border-border bg-surface p-8 text-center">
          <LibraryBig size={30} className="mx-auto text-muted" />
          <h2 className="mt-3 font-display text-base font-semibold text-paper">媒體庫目前還沒有資料</h2>
          <p className="mt-1 text-xs text-muted">
            前往影視庫掃描本地動畫資料夾後，這裡會自動呈現收藏與觀看統計。
          </p>
          {onOpenLibrary && (
            <button
              onClick={onOpenLibrary}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-vermillion px-4 py-2 text-xs font-medium text-ink transition-opacity hover:opacity-90"
            >
              前往影視庫
            </button>
          )}
        </div>
      )}

      {/* KPI Row */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <KpiCard
          label="收藏作品"
          value={`${overview.total_anime}`}
          sub={`已綁定 ${overview.bound_anime} · 未綁定 ${overview.unbound_anime} · 劇場版 ${overview.standalone_movies}`}
          icon={LibraryBig}
          accent
        />
        <KpiCard
          label="已看集數"
          value={`${overview.watched_episodes} / ${overview.total_episodes}`}
          sub={`完成率 ${overview.completion_rate.toFixed(1)}% · 未看 ${overview.unwatched_episodes} 集`}
          icon={CheckCircle2}
        />
        <KpiCard
          label="連續觀看"
          value={`${data.current_streak_days} 天`}
          sub={`近 7 天 ${data.watched_last_7_days} 集 · 近 30 天 ${data.watched_last_30_days} 集`}
          icon={Flame}
          accent
        />
        <KpiCard
          label="媒體庫容量"
          value={formatBytes(overview.total_size_bytes)}
          sub={`元資料覆蓋 ${overview.meta_resolved_count}/${overview.bound_anime} (${overview.meta_coverage_rate.toFixed(1)}%)`}
          icon={HardDrive}
        />
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <section className="rounded-xl border border-border bg-surface p-4 lg:col-span-2">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Activity size={16} className="text-vermillion" />
              <h2 className="text-sm font-medium text-paper">近 30 天觀看趨勢</h2>
            </div>
            <span className="text-[11px] text-muted">
              合計 {data.watched_last_30_days} 集
            </span>
          </div>
          <DailyTrendChart data={data.daily_watch_trend} />
        </section>

        <section className="rounded-xl border border-border bg-surface p-4">
          <div className="mb-3 flex items-center gap-2">
            <Sparkles size={16} className="text-gold" />
            <h2 className="text-sm font-medium text-paper">觀看狀態分布</h2>
          </div>
          <WatchStatusDonut
            distribution={data.watch_status_distribution}
            completionRate={overview.completion_rate}
          />
        </section>
      </div>

      {/* Continue Watching */}
      {data.continue_watching.length > 0 && (
        <section className="rounded-xl border border-border bg-surface p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <PlayCircle size={16} className="text-vermillion" />
              <h2 className="text-sm font-medium text-paper">繼續觀看</h2>
            </div>
            <span className="text-[11px] text-muted">{data.continue_watching.length} 部進行中</span>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {data.continue_watching.map((item) => {
              const clickable = Boolean(item.folder_name && onOpenLibraryItem);
              return (
                <button
                  key={item.folder_name}
                  type="button"
                  disabled={!clickable}
                  onClick={() => {
                    if (item.folder_name && onOpenLibraryItem) {
                      onOpenLibraryItem({
                        folderName: item.folder_name,
                        bgmId: item.bgm_id,
                        season: item.next_season,
                        filename: item.next_episode_filename,
                        relPath: item.next_episode_rel_path,
                      });
                    }
                  }}
                  className={`flex gap-3 rounded-lg border border-border bg-ink/40 p-2.5 text-left transition-colors ${
                    clickable ? "cursor-pointer hover:bg-surface-hover" : "cursor-default"
                  }`}
                >
                  <CoverThumb
                    coverUrl={item.cover_url}
                    title={item.display_title}
                    className="h-16 w-12 shrink-0 rounded-md"
                  />
                  <div className="flex min-w-0 flex-1 flex-col justify-between">
                    <div className="truncate text-xs font-medium text-paper" title={item.display_title}>
                      {item.display_title}
                    </div>
                    <div className="space-y-1">
                      <div className="flex items-center justify-between text-[11px] text-muted">
                        <span>
                          {item.watched_episode_count} / {item.episode_file_count} 集
                        </span>
                        <span className="font-mono text-gold">{item.progress_percent.toFixed(0)}%</span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-hover">
                        <div
                          className="h-full rounded-full bg-vermillion"
                          style={{ width: `${Math.min(100, Math.max(0, item.progress_percent))}%` }}
                        />
                      </div>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Recent Watched & RSS Health */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <section className="rounded-xl border border-border bg-surface p-4 lg:col-span-2">
          <div className="mb-3 flex items-center gap-2">
            <Clock size={16} className="text-gold" />
            <h2 className="text-sm font-medium text-paper">最近觀看</h2>
          </div>
          {data.recent_watched.length === 0 ? (
            <p className="py-6 text-center text-xs text-muted">尚無播放紀錄</p>
          ) : (
            <div className="divide-y divide-border/70">
              {data.recent_watched.slice(0, 5).map((item, idx) => {
                const clickable = Boolean(item.folder_name && onOpenLibraryItem);
                const episodeLabel = item.last_watched_label || item.filename;
                const episodeTooltip = item.last_watched_filename || item.filename;
                return (
                  <button
                    key={`${item.folder_name}-${item.filename}-${idx}`}
                    type="button"
                    disabled={!clickable}
                    onClick={() => {
                      if (item.folder_name && onOpenLibraryItem) {
                        onOpenLibraryItem({
                          folderName: item.folder_name,
                          bgmId: item.bgm_id,
                        });
                      }
                    }}
                    className={`flex w-full items-center gap-3 py-2 text-left transition-colors ${
                      clickable ? "cursor-pointer rounded-md px-1 hover:bg-surface-hover/70" : "cursor-default"
                    }`}
                  >
                    <CoverThumb
                      coverUrl={item.cover_url}
                      title={item.display_title}
                      className="h-11 w-8 shrink-0 rounded"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-xs font-medium text-paper" title={item.display_title}>
                          {item.display_title}
                        </span>
                        {item.is_completed ? (
                          <span className="shrink-0 rounded border border-emerald-500/40 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-500">
                            已完成
                          </span>
                        ) : item.total_episodes != null && item.total_episodes > 0 ? (
                          <span className="shrink-0 rounded border border-border bg-surface-hover px-1.5 py-0.5 font-mono text-[10px] text-muted">
                            觀看中 {item.watched_episode_count ?? 0}/{item.total_episodes}
                          </span>
                        ) : null}
                      </div>
                      <div className="truncate font-mono text-[11px] text-muted" title={episodeTooltip}>
                        {episodeLabel}
                      </div>
                    </div>
                    <span className="shrink-0 text-[11px] text-muted">
                      {formatRelativeTime(item.watched_at)}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-border bg-surface p-4">
          <div className="mb-3 flex items-center gap-2">
            <Rss size={16} className="text-vermillion" />
            <h2 className="text-sm font-medium text-paper">訂閱與下載健康</h2>
          </div>
          <div className="space-y-3 text-xs">
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-lg border border-border bg-ink/40 p-2.5">
                <div className="text-muted">啟用訂閱</div>
                <div className="mt-1 font-display text-lg font-semibold text-paper">
                  {overview.active_subscriptions}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-ink/40 p-2.5">
                <div className="text-muted">當季完結</div>
                <div className="mt-1 font-display text-lg font-semibold text-paper">
                  {overview.completed_season_subscriptions}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-ink/40 p-2.5">
                <div className="text-muted">異常訂閱</div>
                <div
                  className={`mt-1 font-display text-lg font-semibold ${
                    overview.rss_error_subscriptions > 0 ? "text-vermillion" : "text-paper"
                  }`}
                >
                  {overview.rss_error_subscriptions}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-ink/40 p-2.5">
                <div className="flex items-center gap-1 text-muted">
                  <DownloadCloud size={12} />
                  下載任務
                </div>
                <div className="mt-1 font-display text-lg font-semibold text-paper">
                  {overview.total_download_tasks}
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-border bg-ink/40 p-3">
              <div className="mb-2 text-[11px] font-medium text-muted">近 7 天 RSS 命中</div>
              <div className="flex items-center justify-between gap-2">
                <div className="text-center">
                  <div className="font-mono text-sm font-semibold text-paper">
                    {data.recent_rss_matches.added}
                  </div>
                  <div className="text-[11px] text-muted">已加入</div>
                </div>
                <div className="text-center">
                  <div className="font-mono text-sm font-semibold text-vermillion">
                    {data.recent_rss_matches.failed}
                  </div>
                  <div className="text-[11px] text-muted">失敗</div>
                </div>
                <div className="text-center">
                  <div className="font-mono text-sm font-semibold text-gold">
                    {data.recent_rss_matches.skipped}
                  </div>
                  <div className="text-[11px] text-muted">略過</div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>

      {/* Metadata Breakdown Row */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <section className="rounded-xl border border-border bg-surface p-4">
          <h2 className="mb-3 text-sm font-medium text-paper">熱門類型</h2>
          <HorizontalBarList items={data.top_genres} emptyText="尚無類型資料" accent="vermillion" />
        </section>
        <section className="rounded-xl border border-border bg-surface p-4">
          <h2 className="mb-3 text-sm font-medium text-paper">常見動畫公司</h2>
          <HorizontalBarList items={data.top_studios} emptyText="尚無動畫公司資料" accent="gold" />
        </section>
        <section className="rounded-xl border border-border bg-surface p-4">
          <h2 className="mb-3 text-sm font-medium text-paper">分級分布</h2>
          <HorizontalBarList items={data.content_ratings} emptyText="尚無分級資料" accent="vermillion" />
        </section>
      </div>
    </div>
  );
}
