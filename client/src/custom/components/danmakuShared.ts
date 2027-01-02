import type { PreferredSubLang } from "../api";

export type { PreferredSubLang };
export type DanmakuSource = "bilibili" | "bahamut";
export type OutputMode = "standalone" | "merged" | "both";

export const PREFERRED_SUB_LANG_OPTIONS: { value: PreferredSubLang; label: string }[] = [
  { value: "cht", label: "繁體優先" },
  { value: "chs", label: "簡體優先" },
  { value: "default", label: "依檔案預設軌" },
];

export interface SearchResultItem {
  source: DanmakuSource;
  id: string;
  title: string;
  cover: string | null;
  episode_count: number | null;
  subtitle: string | null;
  direct: boolean;
}

export interface SearchResponse {
  source: DanmakuSource;
  items: SearchResultItem[];
  warning?: string | null;
  matched_query?: string | null;
}

export interface DanmakuEpisodeItem {
  episode_id: string;
  ep_id?: string | null;
  index: string;
  title: string;
  long_title: string;
  badge?: string;
  episode_num: number | null;
  duration_sec: number | null;
}

export interface EpisodesResponse {
  source: DanmakuSource;
  id: string;
  title: string;
  episodes: DanmakuEpisodeItem[];
  episode_hint: number | null;
  matched_episode_id: string | null;
  warning?: string | null;
}

export interface TitleCandidate {
  query: string;
  label: string;
  source: string;
}

export interface RememberedWorkEntry {
  source: DanmakuSource;
  work_id: string;
  title: string;
  cover?: string | null;
  subtitle?: string | null;
  episode_count?: number | null;
  updated_at?: string;
}

export interface RememberedMapping {
  last_source: DanmakuSource;
  updated_at?: string;
  sources: Partial<Record<DanmakuSource, RememberedWorkEntry>>;
}

export interface DanmakuContextResponse {
  taiwan_title: string;
  candidates: TitleCandidate[];
  remembered: RememberedMapping | null;
}

export interface EmbeddedSubTrack {
  stream_index: number;
  index: number;
  codec: string;
  codec_display?: string;
  language: string;
  title: string;
  is_default: boolean;
  default?: boolean;
  forced: boolean;
  supported: boolean;
  unsupported_reason?: string | null;
  script_variant?: "cht" | "chs" | null;
  label?: string;
}

export interface ExistingSubItem {
  filename: string;
  matches_video: boolean;
  size_bytes: number;
}

export interface ExistingSubsResponse {
  video_filename: string;
  video_stem: string;
  items: ExistingSubItem[];
  is_mkv?: boolean;
  preferred_sub_lang?: PreferredSubLang;
  embedded_sub_tool?: string | null;
  embedded_tracks?: EmbeddedSubTrack[];
  embedded_best_track?: EmbeddedSubTrack | null;
  embedded_reason?: string | null;
}

export interface BatchStatusItem {
  rel_path: string;
  filename: string;
  video_stem: string;
  episode_num: number | null;
  has_danmaku_ass: boolean;
  has_merged_ass: boolean;
  best_merge_sub: string | null;
  is_mkv: boolean;
  embedded_best_track?: EmbeddedSubTrack | null;
  embedded_reason?: string | null;
}

export interface BatchStatusResponse {
  embedded_sub_tool: string | null;
  preferred_sub_lang?: PreferredSubLang;
  items: BatchStatusItem[];
}

export interface DownloadResultFile {
  kind: "standalone" | "merged";
  filename: string;
  merged_from?: string;
  play_res?: string;
}

export interface DownloadResponse {
  source: DanmakuSource;
  episode_id: string;
  mode: OutputMode;
  total_fetched: number;
  rendered_count: number;
  files: DownloadResultFile[];
  fallback_to_standalone?: boolean;
  warning?: string | null;
}

export function formatDuration(sec: number | null): string | null {
  if (sec == null || !Number.isFinite(sec) || sec <= 0) return null;
  const total = Math.round(sec);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function rememberedToSearchItem(entry: RememberedWorkEntry): SearchResultItem {
  return {
    source: entry.source,
    id: entry.work_id,
    title: entry.title,
    cover: entry.cover ?? null,
    episode_count: entry.episode_count ?? null,
    subtitle: entry.subtitle ?? null,
    direct: false,
  };
}

export function sleepAbortable(ms: number, signal?: AbortSignal): Promise<void> {
  if (!signal) return new Promise((resolve) => window.setTimeout(resolve, ms));
  if (signal.aborted) return Promise.reject(new DOMException("Aborted", "AbortError"));
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      window.clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

export function buildDownloadSummary(res: DownloadResponse): string {
  const names = res.files.map((f) => f.filename).join("、");
  const base = `彈幕已產生（寫入 ${res.rendered_count} 條）：${names}`;
  return res.warning ? `${base}（${res.warning}）` : base;
}

export function formatEmbeddedTrackOption(track: EmbeddedSubTrack): string {
  const idx = track.stream_index ?? track.index;
  const parts = ["MKV 內封", `軌 #${idx}`];
  if (track.title?.trim()) parts.push(track.title.trim());
  if (track.language?.trim()) parts.push(track.language.trim());
  const codecText = (track.codec_display || track.codec || "").toUpperCase();
  if (codecText) parts.push(codecText);
  let text = parts.join(" · ");
  if (track.is_default || track.default) {
    text += " (預設)";
  }
  if (!track.supported) {
    text += `（無法合併：${track.unsupported_reason || "不支援此格式"}）`;
  }
  return text;
}

export function formatEmbeddedTrackBadge(track: EmbeddedSubTrack): string {
  const idx = track.stream_index ?? track.index;
  if (track.script_variant === "cht") return `內封 軌#${idx} 繁體`;
  if (track.script_variant === "chs") return `內封 軌#${idx} 簡體`;
  const codecText = (track.codec_display || track.codec || "SUB").toUpperCase();
  return `內封 軌#${idx} ${codecText}`;
}
