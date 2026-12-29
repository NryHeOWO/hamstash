import { API_BASE } from "../api";

export interface CustomSettings {
  has_tmdb_api_key: boolean;
  tmdb_api_key_preview: string;
  has_bilibili_cookie: boolean;
  bilibili_cookie_preview: string;
  changelog_url: string;
  danmaku_font: string;
  danmaku_font_size: number;
  danmaku_opacity: number;
  danmaku_area: number;
  danmaku_speed_sec: number;
  danmaku_max_density: number;
}

export interface CustomSettingsPatch {
  tmdb_api_key?: string;
  clear_tmdb_api_key?: boolean;
  changelog_url?: string;
  bilibili_cookie?: string;
  clear_bilibili_cookie?: boolean;
  danmaku_font?: string;
  danmaku_font_size?: number;
  danmaku_opacity?: number;
  danmaku_area?: number;
  danmaku_speed_sec?: number;
  danmaku_max_density?: number;
}

export async function customFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  const headers = new Headers(init?.headers);
  if (init?.body !== undefined && !headers.has("Content-Type") && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${normalized}`, {
    ...init,
    headers,
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body && typeof body.detail === "string") {
        detail = body.detail;
      }
    } catch {
      // ignore non-JSON error bodies
    }
    throw new Error(detail);
  }

  return res.json() as Promise<T>;
}

export function getCustomSettings(): Promise<CustomSettings> {
  return customFetch<CustomSettings>("/custom/settings");
}

export function updateCustomSettings(patch: CustomSettingsPatch): Promise<CustomSettings> {
  return customFetch<CustomSettings>("/custom/settings", {
    method: "PUT",
    body: JSON.stringify(patch),
  });
}

export interface AnimeThemeSong {
  slug: string;
  type: string;
  sequence: number | null;
  label: string;
  song_title: string;
  artists: string[];
  episodes: string;
}

export interface AnimeThemeLookupResult {
  anime_name: string;
  anime_slug: string;
  match_method: string;
  themes: AnimeThemeSong[];
}

export interface AnimeThemeLookupResponse {
  result: AnimeThemeLookupResult | null;
}

export function lookupAnimeThemes(params: {
  folderName?: string;
  bgmId?: number | null;
  title?: string;
}): Promise<AnimeThemeLookupResponse> {
  const qs = new URLSearchParams();
  if (params.folderName) qs.set("folder_name", params.folderName);
  if (params.bgmId) qs.set("bgm_id", String(params.bgmId));
  if (params.title?.trim()) qs.set("title", params.title.trim());
  return customFetch<AnimeThemeLookupResponse>(`/custom/animethemes/lookup?${qs.toString()}`);
}
