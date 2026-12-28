import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Check,
  Download,
  Film,
  Loader2,
  Music,
  Play,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { customFetch } from "../api";
import { videoPath } from "../../pages/library/paths";
import { openPlayer } from "../../pages/library/playback";
import type { AppSettings } from "../../pages/library/types";
import { btnGhost, btnPrimary, control } from "../../pages/library/ui";

export interface LocalThemeFile {
  filename: string;
  rel_path: string;
  size_bytes: number;
  kind: "video" | "audio";
}

interface ThemeVideo {
  basename: string;
  filename: string;
  resolution: number | null;
  nc: boolean;
  subbed: boolean;
  source: string;
  overlap: string;
  size: number | null;
  link: string;
  audio_link: string;
  tags: string[];
  local_video_filename: string;
  local_audio_filename: string;
  video_saved: boolean;
  audio_saved: boolean;
}

interface ThemeEntry {
  version: number | null;
  episodes: string;
  nsfw: boolean;
  spoiler: boolean;
  videos: ThemeVideo[];
}

interface AnimeTheme {
  slug: string;
  type: string;
  sequence: number | null;
  song_title: string;
  artists: string[];
  entries: ThemeEntry[];
}

interface ThemeLookupResult {
  anime_name: string;
  anime_slug: string;
  match_method: string;
  themes: AnimeTheme[];
}

interface LookupResponse {
  result: ThemeLookupResult | null;
  local_files: LocalThemeFile[];
}

interface LocalListResponse {
  items: LocalThemeFile[];
}

export interface ThemesDrawerProps {
  folderName: string;
  displayTitle?: string;
  bgmId?: number | null;
  settings: AppSettings;
  onClose: () => void;
}

function formatBytes(bytes: number | null | undefined): string {
  if (!bytes || bytes <= 0) return "";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function themeLabel(theme: AnimeTheme): string {
  const base = theme.type || "THEME";
  return theme.sequence ? `${base}${theme.sequence}` : theme.slug || base;
}

export function ThemesDrawer({
  folderName,
  displayTitle,
  bgmId,
  settings,
  onClose,
}: ThemesDrawerProps) {
  const [localFiles, setLocalFiles] = useState<LocalThemeFile[]>([]);
  const [lookupResult, setLookupResult] = useState<ThemeLookupResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [searching, setSearching] = useState(false);
  const [searchQuery, setSearchQuery] = useState(displayTitle || folderName);
  const [error, setError] = useState<string | null>(null);
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);
  const [deletingFile, setDeletingFile] = useState<string | null>(null);

  const localNames = useMemo(
    () => new Set(localFiles.map((item) => item.filename)),
    [localFiles],
  );

  const loadThemes = useCallback(
    async (opts?: { manualTitle?: string }) => {
      const isManual = !!opts?.manualTitle;
      if (isManual) {
        setSearching(true);
      } else {
        setLoading(true);
      }
      setError(null);

      try {
        const params = new URLSearchParams({ folder_name: folderName });
        if (isManual) {
          params.set("title", opts!.manualTitle!.trim());
        } else {
          if (bgmId) params.set("bgm_id", String(bgmId));
          const fallbackTitle = (displayTitle || folderName).trim();
          if (fallbackTitle) params.set("title", fallbackTitle);
        }
        const data = await customFetch<LookupResponse>(
          `/custom/animethemes/lookup?${params.toString()}`,
        );
        setLookupResult(data.result);
        setLocalFiles(Array.isArray(data.local_files) ? data.local_files : []);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load AnimeThemes data");
      } finally {
        setLoading(false);
        setSearching(false);
      }
    },
    [folderName, bgmId, displayTitle],
  );

  const refreshLocal = useCallback(async () => {
    try {
      const params = new URLSearchParams({ folder_name: folderName });
      const data = await customFetch<LocalListResponse>(
        `/custom/animethemes/local?${params.toString()}`,
      );
      setLocalFiles(Array.isArray(data.items) ? data.items : []);
    } catch {
      // keep existing local list on transient refresh failure
    }
  }, [folderName]);

  useEffect(() => {
    void loadThemes();
  }, [loadThemes]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !downloadingKey && !deletingFile) {
        onClose();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClose, downloadingKey, deletingFile]);

  const handleDownload = async (
    theme: AnimeTheme,
    video: ThemeVideo,
    kind: "video" | "audio",
  ) => {
    const url = kind === "audio" ? video.audio_link : video.link;
    if (!url || downloadingKey) return;
    const key = `${theme.slug}:${video.basename}:${kind}`;
    setDownloadingKey(key);
    setError(null);
    try {
      await customFetch<LocalThemeFile>("/custom/animethemes/download", {
        method: "POST",
        body: JSON.stringify({
          folder_name: folderName,
          slug: theme.slug,
          song_title: theme.song_title,
          url,
          tags: video.tags,
          kind,
        }),
      });
      await refreshLocal();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed");
    } finally {
      setDownloadingKey(null);
    }
  };

  const handleDelete = async (filename: string) => {
    if (deletingFile) return;
    setDeletingFile(filename);
    setError(null);
    try {
      const params = new URLSearchParams({
        folder_name: folderName,
        filename,
      });
      await customFetch(`/custom/animethemes/local?${params.toString()}`, {
        method: "DELETE",
      });
      setPendingDelete(null);
      setLocalFiles((prev) => prev.filter((item) => item.filename !== filename));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    } finally {
      setDeletingFile(null);
    }
  };

  const handlePlayLocal = (file: LocalThemeFile) => {
    // Open directly without calling postWatch so themes never affect episode counts or history.
    void openPlayer(settings, [videoPath(settings.library_root, file.rel_path)]);
  };

  const handleManualSearch = (event: React.FormEvent) => {
    event.preventDefault();
    const query = searchQuery.trim();
    if (!query || searching) return;
    void loadThemes({ manualTitle: query });
  };

  const groupedThemes = useMemo(() => {
    const op: AnimeTheme[] = [];
    const ed: AnimeTheme[] = [];
    const other: AnimeTheme[] = [];
    for (const theme of lookupResult?.themes ?? []) {
      if (theme.type === "OP") op.push(theme);
      else if (theme.type === "ED") ed.push(theme);
      else other.push(theme);
    }
    return [
      { key: "OP", title: "Opening (OP)", items: op },
      { key: "ED", title: "Ending (ED)", items: ed },
      { key: "OTHER", title: "Other Themes", items: other },
    ].filter((group) => group.items.length > 0);
  }, [lookupResult]);

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-xs"
      onClick={(e) => {
        if (e.target === e.currentTarget && !downloadingKey && !deletingFile) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-2xl flex-col border-l border-border bg-ink text-paper shadow-2xl">
        <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <h2 className="truncate font-display text-lg text-paper">
              OP / ED Themes
            </h2>
            <p className="truncate font-mono text-[11px] text-muted">
              {displayTitle || folderName}
              {lookupResult ? ` · ${lookupResult.anime_name} (${lookupResult.match_method})` : ""}
            </p>
          </div>
          <button onClick={onClose} className={btnGhost} aria-label="Close themes drawer">
            <X size={14} />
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
            placeholder="Search AnimeThemes by title..."
            className={`${control} min-w-0 flex-1`}
          />
          <button type="submit" disabled={searching || !searchQuery.trim()} className={btnPrimary}>
            {searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
            Search
          </button>
        </form>

        {error && (
          <div className="mx-5 mt-3 rounded-md border border-vermillion/40 bg-vermillion/10 px-3 py-2 text-xs text-vermillion">
            {error}
          </div>
        )}

        <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-4">
          <section>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="font-mono text-xs font-medium uppercase tracking-wider text-muted">
                Local Themes ({localFiles.length})
              </h3>
            </div>
            {localFiles.length === 0 ? (
              <div className="rounded-md border border-border bg-surface px-3 py-3 text-xs text-muted">
                No downloaded OP/ED files in Themes/ yet.
              </div>
            ) : (
              <div className="divide-y divide-border rounded-md border border-border bg-surface">
                {localFiles.map((file) => (
                  <div
                    key={file.filename}
                    className="flex items-center justify-between gap-3 px-3 py-2.5"
                  >
                    <div className="flex min-w-0 flex-1 items-center gap-2.5">
                      {file.kind === "audio" ? (
                        <Music size={14} className="shrink-0 text-vermillion" />
                      ) : (
                        <Film size={14} className="shrink-0 text-vermillion" />
                      )}
                      <div className="min-w-0">
                        <div className="truncate text-sm text-paper">{file.filename}</div>
                        <div className="font-mono text-[11px] text-muted">
                          {file.kind === "audio" ? "Audio" : "Video"}
                          {file.size_bytes > 0 ? ` · ${formatBytes(file.size_bytes)}` : ""}
                        </div>
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5">
                      <button onClick={() => handlePlayLocal(file)} className={btnGhost}>
                        <Play size={14} fill="currentColor" />
                        Play
                      </button>
                      {pendingDelete === file.filename ? (
                        <>
                          <button
                            disabled={deletingFile === file.filename}
                            onClick={() => handleDelete(file.filename)}
                            className={btnPrimary}
                          >
                            {deletingFile === file.filename ? (
                              <Loader2 size={14} className="animate-spin" />
                            ) : (
                              "Confirm"
                            )}
                          </button>
                          <button onClick={() => setPendingDelete(null)} className={btnGhost}>
                            Cancel
                          </button>
                        </>
                      ) : (
                        <button
                          onClick={() => setPendingDelete(file.filename)}
                          className={btnGhost}
                          title="Delete local file"
                        >
                          <Trash2 size={14} />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section>
            <h3 className="mb-2 font-mono text-xs font-medium uppercase tracking-wider text-muted">
              AnimeThemes.moe
            </h3>

            {loading ? (
              <div className="flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-6 text-xs text-muted">
                <Loader2 size={14} className="animate-spin" />
                Looking up themes...
              </div>
            ) : !lookupResult || groupedThemes.length === 0 ? (
              <div className="rounded-md border border-border bg-surface px-3 py-4 text-xs text-muted">
                No themes found automatically. Try searching by English or romaji title above.
              </div>
            ) : (
              <div className="space-y-4">
                {groupedThemes.map((group) => (
                  <div key={group.key} className="space-y-2">
                    <h4 className="font-display text-sm text-vermillion">{group.title}</h4>
                    {group.items.map((theme) => (
                      <div
                        key={`${theme.slug}-${theme.type}-${theme.sequence ?? "x"}`}
                        className="rounded-md border border-border bg-surface p-3"
                      >
                        <div className="mb-2 min-w-0">
                          <div className="flex flex-wrap items-baseline gap-2">
                            <span className="font-mono text-xs font-semibold text-vermillion">
                              {themeLabel(theme)}
                            </span>
                            <span className="text-sm font-medium text-paper">
                              {theme.song_title || "Untitled"}
                            </span>
                          </div>
                          {theme.artists.length > 0 && (
                            <div className="truncate font-mono text-[11px] text-muted">
                              {theme.artists.join(", ")}
                            </div>
                          )}
                        </div>

                        <div className="space-y-2">
                          {theme.entries.map((entry, entryIdx) => (
                            <div key={`${theme.slug}-e${entry.version ?? entryIdx}`} className="space-y-1.5">
                              {(entry.version || entry.episodes || entry.nsfw || entry.spoiler) && (
                                <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-muted">
                                  {entry.version ? <span>v{entry.version}</span> : null}
                                  {entry.episodes ? <span>Ep {entry.episodes}</span> : null}
                                  {entry.nsfw && (
                                    <span className="rounded border border-vermillion/40 px-1 text-vermillion">
                                      NSFW
                                    </span>
                                  )}
                                  {entry.spoiler && (
                                    <span className="rounded border border-vermillion/40 px-1 text-vermillion">
                                      Spoiler
                                    </span>
                                  )}
                                </div>
                              )}

                              {entry.videos.map((video) => {
                                const videoKey = `${theme.slug}:${video.basename}:video`;
                                const audioKey = `${theme.slug}:${video.basename}:audio`;
                                const videoSaved =
                                  video.video_saved || localNames.has(video.local_video_filename);
                                const audioSaved =
                                  video.audio_saved || localNames.has(video.local_audio_filename);

                                return (
                                  <div
                                    key={video.basename || video.link}
                                    className="flex flex-wrap items-center justify-between gap-2 rounded border border-border/70 bg-ink/40 px-2.5 py-2"
                                  >
                                    <div className="flex min-w-0 flex-wrap items-center gap-1.5 font-mono text-[11px]">
                                      {video.nc && (
                                        <span className="rounded border border-border bg-surface px-1.5 py-0.5 text-paper">
                                          NC
                                        </span>
                                      )}
                                      {video.source && (
                                        <span className="rounded border border-border bg-surface px-1.5 py-0.5 text-paper">
                                          {video.source.toUpperCase()}
                                        </span>
                                      )}
                                      {video.subbed && (
                                        <span className="rounded border border-border bg-surface px-1.5 py-0.5 text-paper">
                                          Sub
                                        </span>
                                      )}
                                      {video.resolution ? (
                                        <span className="rounded border border-border bg-surface px-1.5 py-0.5 text-muted">
                                          {video.resolution}p
                                        </span>
                                      ) : null}
                                      {video.size ? (
                                        <span className="text-muted">{formatBytes(video.size)}</span>
                                      ) : null}
                                    </div>

                                    <div className="flex shrink-0 items-center gap-1.5">
                                      {video.link && (
                                        <button
                                          disabled={!!downloadingKey}
                                          onClick={() => handleDownload(theme, video, "video")}
                                          className={videoSaved ? btnGhost : btnPrimary}
                                        >
                                          {downloadingKey === videoKey ? (
                                            <Loader2 size={14} className="animate-spin" />
                                          ) : videoSaved ? (
                                            <Check size={14} />
                                          ) : (
                                            <Download size={14} />
                                          )}
                                          {videoSaved ? "Saved .webm" : "Video .webm"}
                                        </button>
                                      )}
                                      {video.audio_link && (
                                        <button
                                          disabled={!!downloadingKey}
                                          onClick={() => handleDownload(theme, video, "audio")}
                                          className={btnGhost}
                                        >
                                          {downloadingKey === audioKey ? (
                                            <Loader2 size={14} className="animate-spin" />
                                          ) : audioSaved ? (
                                            <Check size={14} />
                                          ) : (
                                            <Music size={14} />
                                          )}
                                          {audioSaved ? "Saved .ogg" : "Audio .ogg"}
                                        </button>
                                      )}
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}

export default ThemesDrawer;
