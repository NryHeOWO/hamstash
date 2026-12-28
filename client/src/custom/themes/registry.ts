export interface ThemeSwatches {
  ink: string;
  surface: string;
  hover: string;
  border: string;
  accent: string;
  accent2: string;
  paper: string;
  muted: string;
  score: string;
}

export interface ThemeDefinition {
  id: string;
  label: string;
  subtitle: string;
  group: "original" | "gpt-chan";
  isDark: boolean;
  swatches: ThemeSwatches;
  wallpaper?: string;
  portrait?: string;
}

export interface GptChanPose {
  id: string;
  label: string;
  src: string;
}

export interface ThemeOptions {
  wallpaperEnabled: boolean;
  wallpaperOpacity: number;
  mascotEnabled: boolean;
  mascotPose: string;
}

export const THEME_OPTIONS_KEY = "custom-theme-options";
export const THEME_OPTIONS_EVENT = "custom-theme-options-changed";
export const WALLPAPER_OPACITY_MIN = 0.06;
export const WALLPAPER_OPACITY_MAX = 0.35;

export const THEMES: readonly ThemeDefinition[] = [
  {
    id: "dark",
    label: "原版深色",
    subtitle: "默认深蓝黑配色",
    group: "original",
    isDark: true,
    swatches: {
      ink: "#0b1020",
      surface: "#131a2e",
      hover: "#1a2440",
      border: "#232d4a",
      accent: "#4f8cff",
      accent2: "#38bdf8",
      paper: "#eef1f7",
      muted: "#7c88a8",
      score: "#f5c16c",
    },
  },
  {
    id: "light",
    label: "原版淺色",
    subtitle: "默认浅灰白配色",
    group: "original",
    isDark: false,
    swatches: {
      ink: "#f6f7fb",
      surface: "#ffffff",
      hover: "#eef1f7",
      border: "#dde3ef",
      accent: "#2f6fed",
      accent2: "#0891b2",
      paper: "#101526",
      muted: "#6b7690",
      score: "#9a6b12",
    },
  },
  {
    id: "gpt-chan",
    label: "GPT娘 · 白龍",
    subtitle: "珍珠白 × 紫藤 × 香檳金",
    group: "gpt-chan",
    isDark: false,
    swatches: {
      ink: "#f8f7fc",
      surface: "#ffffffe0",
      hover: "#f1eef9",
      border: "#dfd8ee",
      accent: "#7c63d6",
      accent2: "#c9a45c",
      paper: "#262138",
      muted: "#6d6585",
      score: "#b8862d",
    },
    wallpaper: "/custom-themes/gpt-chan/wallpaper-white.webp",
    portrait: "/custom-themes/gpt-chan/portrait-white.webp",
  },
  {
    id: "gpt-chan-dark",
    label: "GPT娘 · 黑龍",
    subtitle: "黑曜紫 × 亮紫晶 × 香檳金",
    group: "gpt-chan",
    isDark: true,
    swatches: {
      ink: "#0e0b16",
      surface: "#181326e6",
      hover: "#241c38",
      border: "#32284d",
      accent: "#a98bff",
      accent2: "#e5c17b",
      paper: "#f3f0fa",
      muted: "#988eb5",
      score: "#f0ca78",
    },
    wallpaper: "/custom-themes/gpt-chan/portrait-black.webp",
    portrait: "/custom-themes/gpt-chan/portrait-black.webp",
  },
];

export const GPT_CHAN_POSES: readonly GptChanPose[] = [
  {
    id: "idle",
    label: "待機",
    src: "/custom-themes/gpt-chan/chibi-idle.webp",
  },
  {
    id: "proud",
    label: "得意",
    src: "/custom-themes/gpt-chan/chibi-proud.webp",
  },
  {
    id: "coffee",
    label: "咖啡",
    src: "/custom-themes/gpt-chan/chibi-coffee.webp",
  },
  {
    id: "drawing",
    label: "繪畫",
    src: "/custom-themes/gpt-chan/chibi-drawing.webp",
  },
  {
    id: "puffed",
    label: "鼓臉",
    src: "/custom-themes/gpt-chan/chibi-puffed.webp",
  },
  {
    id: "niang",
    label: "頭像",
    src: "/custom-themes/gpt-chan/avatar-niang.webp",
  },
];

export const DEFAULT_THEME_OPTIONS: ThemeOptions = {
  wallpaperEnabled: true,
  wallpaperOpacity: 0.14,
  mascotEnabled: true,
  mascotPose: "idle",
};

const THEME_IDS = new Set(THEMES.map((t) => t.id));
const POSE_IDS = new Set(GPT_CHAN_POSES.map((p) => p.id));

export function isValidTheme(id: unknown): id is string {
  return typeof id === "string" && THEME_IDS.has(id);
}

export function resolveTheme(raw: unknown, fallback: string = "dark"): string {
  if (isValidTheme(raw)) return raw;
  return isValidTheme(fallback) ? fallback : "dark";
}

export function isGptChanTheme(id: string): boolean {
  return id === "gpt-chan" || id === "gpt-chan-dark";
}

export function getThemeDefinition(id: string): ThemeDefinition | undefined {
  return THEMES.find((t) => t.id === id);
}

export function clampWallpaperOpacity(val: number): number {
  if (!Number.isFinite(val)) return DEFAULT_THEME_OPTIONS.wallpaperOpacity;
  if (val < WALLPAPER_OPACITY_MIN) return WALLPAPER_OPACITY_MIN;
  if (val > WALLPAPER_OPACITY_MAX) return WALLPAPER_OPACITY_MAX;
  return val;
}

function normalizePose(pose: unknown): string {
  return typeof pose === "string" && POSE_IDS.has(pose)
    ? pose
    : DEFAULT_THEME_OPTIONS.mascotPose;
}

export function loadThemeOptions(): ThemeOptions {
  if (typeof window === "undefined") {
    return { ...DEFAULT_THEME_OPTIONS };
  }
  try {
    const raw = window.localStorage.getItem(THEME_OPTIONS_KEY);
    if (!raw) return { ...DEFAULT_THEME_OPTIONS };
    const parsed = JSON.parse(raw) as Partial<Record<keyof ThemeOptions, unknown>>;
    return {
      wallpaperEnabled:
        typeof parsed.wallpaperEnabled === "boolean"
          ? parsed.wallpaperEnabled
          : DEFAULT_THEME_OPTIONS.wallpaperEnabled,
      wallpaperOpacity:
        typeof parsed.wallpaperOpacity === "number"
          ? clampWallpaperOpacity(parsed.wallpaperOpacity)
          : DEFAULT_THEME_OPTIONS.wallpaperOpacity,
      mascotEnabled:
        typeof parsed.mascotEnabled === "boolean"
          ? parsed.mascotEnabled
          : DEFAULT_THEME_OPTIONS.mascotEnabled,
      mascotPose: normalizePose(parsed.mascotPose),
    };
  } catch {
    return { ...DEFAULT_THEME_OPTIONS };
  }
}

export function saveThemeOptions(patch: Partial<ThemeOptions>): ThemeOptions {
  const current = loadThemeOptions();
  const next: ThemeOptions = {
    wallpaperEnabled:
      typeof patch.wallpaperEnabled === "boolean"
        ? patch.wallpaperEnabled
        : current.wallpaperEnabled,
    wallpaperOpacity:
      typeof patch.wallpaperOpacity === "number"
        ? clampWallpaperOpacity(patch.wallpaperOpacity)
        : current.wallpaperOpacity,
    mascotEnabled:
      typeof patch.mascotEnabled === "boolean"
        ? patch.mascotEnabled
        : current.mascotEnabled,
    mascotPose:
      patch.mascotPose !== undefined
        ? normalizePose(patch.mascotPose)
        : current.mascotPose,
  };
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(THEME_OPTIONS_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage quota or restricted context errors.
    }
    window.dispatchEvent(
      new CustomEvent<ThemeOptions>(THEME_OPTIONS_EVENT, { detail: next }),
    );
  }
  return next;
}
