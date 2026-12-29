export type DanmakuOverflowMode = "drop" | "overlap";
export type DanmakuFixedMode = "keep" | "scroll" | "hide";

export interface DanmakuStyleConfig {
  font_name: string;
  bold: boolean;
  font_size: number;
  outline: number;
  shadow: number;
  opacity: number;
  scroll_duration: number;
  fixed_duration: number;
  screen_area: number;
  line_height_scale: number;
  horizontal_gap: number;
  margin_top: number;
  density_percent: number;
  overflow_mode: DanmakuOverflowMode;
  top_mode: DanmakuFixedMode;
  bottom_mode: DanmakuFixedMode;
  allow_color: boolean;
  dedup_window_sec: number;
  blocked_keywords: string[];
}

export interface DanmakuStyleLegacyFields {
  danmaku_font?: string;
  danmaku_font_size?: number;
  danmaku_opacity?: number;
  danmaku_area?: number;
  danmaku_speed_sec?: number;
}

export interface DanmakuStylePreset {
  id: "clean" | "standard" | "minimal";
  label: string;
  description: string;
  values: Partial<DanmakuStyleConfig>;
}

export const QUICK_DANMAKU_FONTS = [
  "Microsoft JhengHei",
  "Microsoft YaHei",
  "Noto Sans TC",
  "SimHei",
] as const;

export const DEFAULT_DANMAKU_STYLE: DanmakuStyleConfig = {
  font_name: "Microsoft JhengHei",
  bold: true,
  font_size: 34,
  outline: 1.5,
  shadow: 0,
  opacity: 80,
  scroll_duration: 14,
  fixed_duration: 4,
  screen_area: 45,
  line_height_scale: 1.25,
  horizontal_gap: 60,
  margin_top: 12,
  density_percent: 100,
  overflow_mode: "drop",
  top_mode: "keep",
  bottom_mode: "hide",
  allow_color: true,
  dedup_window_sec: 3,
  blocked_keywords: [],
};

export const DANMAKU_STYLE_PRESETS: DanmakuStylePreset[] = [
  {
    id: "clean",
    label: "清爽追番",
    description: "30px · 16s · 40% · 密度 75% · 隱藏底部",
    values: {
      bold: true,
      font_size: 30,
      outline: 1.5,
      shadow: 0,
      opacity: 80,
      scroll_duration: 16,
      fixed_duration: 4,
      screen_area: 40,
      line_height_scale: 1.25,
      horizontal_gap: 60,
      margin_top: 12,
      density_percent: 75,
      overflow_mode: "drop",
      top_mode: "keep",
      bottom_mode: "hide",
      allow_color: true,
      dedup_window_sec: 3,
    },
  },
  {
    id: "standard",
    label: "標準模式",
    description: "36px · 12s · 50% · 密度 100%",
    values: {
      bold: true,
      font_size: 36,
      outline: 1.5,
      shadow: 0,
      opacity: 80,
      scroll_duration: 12,
      fixed_duration: 4,
      screen_area: 50,
      line_height_scale: 1.25,
      horizontal_gap: 60,
      margin_top: 12,
      density_percent: 100,
      overflow_mode: "drop",
      top_mode: "keep",
      bottom_mode: "hide",
      allow_color: true,
      dedup_window_sec: 3,
    },
  },
  {
    id: "minimal",
    label: "極簡低干擾",
    description: "28px · 18s · 35% · 密度 50% · 純白",
    values: {
      bold: false,
      font_size: 28,
      outline: 1.2,
      shadow: 0,
      opacity: 70,
      scroll_duration: 18,
      fixed_duration: 4,
      screen_area: 35,
      line_height_scale: 1.3,
      horizontal_gap: 80,
      margin_top: 12,
      density_percent: 50,
      overflow_mode: "drop",
      top_mode: "hide",
      bottom_mode: "hide",
      allow_color: false,
      dedup_window_sec: 4,
    },
  },
];

function clampNum(value: unknown, min: number, max: number, fallback: number, decimals = 2): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  const clamped = Math.min(max, Math.max(min, num));
  const factor = 10 ** decimals;
  return Math.round(clamped * factor) / factor;
}

function toPercent(value: unknown, min: number, max: number, fallback: number): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  const pct = num > 0 && num <= 1 ? num * 100 : num;
  return Math.round(Math.min(max, Math.max(min, pct)));
}

export function parseBlockedKeywordsInput(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(/[\r\n,，]+/)) {
    const cleaned = part.trim();
    if (!cleaned) continue;
    const key = cleaned.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(cleaned);
    if (out.length >= 200) break;
  }
  return out;
}

export function normalizeDanmakuStyle(
  input?: Partial<DanmakuStyleConfig> | null,
  legacy?: DanmakuStyleLegacyFields | null,
): DanmakuStyleConfig {
  const base: DanmakuStyleConfig = {
    ...DEFAULT_DANMAKU_STYLE,
    blocked_keywords: [],
  };

  if (legacy) {
    if (typeof legacy.danmaku_font === "string" && legacy.danmaku_font.trim()) {
      base.font_name = legacy.danmaku_font.trim();
    }
    if (legacy.danmaku_font_size != null) {
      base.font_size = Math.round(clampNum(legacy.danmaku_font_size, 18, 60, base.font_size, 0));
    }
    if (legacy.danmaku_opacity != null) {
      base.opacity = toPercent(legacy.danmaku_opacity, 10, 100, base.opacity);
    }
    if (legacy.danmaku_area != null) {
      base.screen_area = toPercent(legacy.danmaku_area, 20, 100, base.screen_area);
    }
    if (legacy.danmaku_speed_sec != null) {
      base.scroll_duration = clampNum(legacy.danmaku_speed_sec, 6, 24, base.scroll_duration, 1);
    }
  }

  if (input && typeof input === "object") {
    if (typeof input.font_name === "string" && input.font_name.trim()) {
      base.font_name = input.font_name.replace(/,/g, " ").trim().slice(0, 120);
    }
    if (typeof input.bold === "boolean") base.bold = input.bold;
    if (input.font_size != null) {
      base.font_size = Math.round(clampNum(input.font_size, 18, 60, base.font_size, 0));
    }
    if (input.outline != null) {
      base.outline = clampNum(input.outline, 0, 4, base.outline, 2);
    }
    if (input.shadow != null) {
      base.shadow = clampNum(input.shadow, 0, 3, base.shadow, 2);
    }
    if (input.opacity != null) {
      base.opacity = toPercent(input.opacity, 10, 100, base.opacity);
    }
    if (input.scroll_duration != null) {
      base.scroll_duration = clampNum(input.scroll_duration, 6, 24, base.scroll_duration, 1);
    }
    if (input.fixed_duration != null) {
      base.fixed_duration = clampNum(input.fixed_duration, 2, 8, base.fixed_duration, 1);
    }
    if (input.screen_area != null) {
      base.screen_area = toPercent(input.screen_area, 20, 100, base.screen_area);
    }
    if (input.line_height_scale != null) {
      base.line_height_scale = clampNum(input.line_height_scale, 1, 1.6, base.line_height_scale, 2);
    }
    if (input.horizontal_gap != null) {
      base.horizontal_gap = Math.round(clampNum(input.horizontal_gap, 20, 140, base.horizontal_gap, 0));
    }
    if (input.margin_top != null) {
      base.margin_top = Math.round(clampNum(input.margin_top, 0, 100, base.margin_top, 0));
    }
    if (input.density_percent != null) {
      base.density_percent = Math.round(clampNum(input.density_percent, 10, 100, base.density_percent, 0));
    }
    if (input.overflow_mode === "drop" || input.overflow_mode === "overlap") {
      base.overflow_mode = input.overflow_mode;
    }
    if (input.top_mode === "keep" || input.top_mode === "scroll" || input.top_mode === "hide") {
      base.top_mode = input.top_mode;
    }
    if (input.bottom_mode === "hide" || input.bottom_mode === "scroll" || input.bottom_mode === "keep") {
      base.bottom_mode = input.bottom_mode;
    }
    if (typeof input.allow_color === "boolean") base.allow_color = input.allow_color;
    if (input.dedup_window_sec != null) {
      base.dedup_window_sec = clampNum(input.dedup_window_sec, 0, 10, base.dedup_window_sec, 1);
    }
    if (Array.isArray(input.blocked_keywords)) {
      base.blocked_keywords = parseBlockedKeywordsInput(input.blocked_keywords.join("\n"));
    }
  }

  return base;
}

export function applyDanmakuPreset(
  current: DanmakuStyleConfig,
  presetId: DanmakuStylePreset["id"],
): DanmakuStyleConfig {
  const preset = DANMAKU_STYLE_PRESETS.find((item) => item.id === presetId);
  if (!preset) return current;
  return normalizeDanmakuStyle({
    ...current,
    ...preset.values,
    font_name: current.font_name,
    blocked_keywords: [...current.blocked_keywords],
  });
}
