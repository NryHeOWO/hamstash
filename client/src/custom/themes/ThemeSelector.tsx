import { useEffect, useState } from "react";
import { Check, Image, Sparkles } from "lucide-react";
import { useTheme } from "../../theme/ThemeContext";
import {
  GPT_CHAN_POSES,
  THEME_OPTIONS_EVENT,
  THEME_OPTIONS_KEY,
  THEMES,
  WALLPAPER_OPACITY_MAX,
  WALLPAPER_OPACITY_MIN,
  clampWallpaperOpacity,
  isGptChanTheme,
  loadThemeOptions,
  saveThemeOptions,
  type ThemeOptions,
} from "./registry";

export function ThemeSelector() {
  const { theme, setTheme } = useTheme();
  const [options, setOptions] = useState<ThemeOptions>(() => loadThemeOptions());

  useEffect(() => {
    const sync = () => setOptions(loadThemeOptions());
    const onCustom = (event: Event) => {
      const detail = (event as CustomEvent<ThemeOptions>).detail;
      setOptions(detail ?? loadThemeOptions());
    };
    const onStorage = (event: StorageEvent) => {
      if (event.key === THEME_OPTIONS_KEY) sync();
    };
    window.addEventListener(THEME_OPTIONS_EVENT, onCustom);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(THEME_OPTIONS_EVENT, onCustom);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const updateOptions = (patch: Partial<ThemeOptions>) => {
    const next = saveThemeOptions(patch);
    setOptions(next);
  };

  const gptActive = isGptChanTheme(theme);

  return (
    <div className="mb-6 rounded-md border border-border bg-surface p-4">
      <div className="mb-1 flex items-center gap-2 text-sm">
        <Sparkles size={14} className="text-vermillion" />
        <span>外观与主题</span>
      </div>
      <p className="mb-3 font-mono text-[11px] text-muted">
        选择原版或 GPT娘 主题配色，立即生效并保存在本机
      </p>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {THEMES.map((item) => {
          const active = theme === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTheme(item.id)}
              aria-pressed={active}
              className={`group flex flex-col gap-2 rounded-md border p-3 text-left transition-colors ${
                active
                  ? "border-vermillion bg-surface-hover"
                  : "border-border hover:border-vermillion/70 hover:bg-surface-hover/60"
              }`}
            >
              <div className="flex w-full items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2">
                  {item.portrait ? (
                    <img
                      src={item.portrait}
                      alt={item.label}
                      className="h-8 w-8 shrink-0 rounded-full border border-border object-cover object-top"
                      loading="lazy"
                    />
                  ) : (
                    <div
                      className="h-8 w-8 shrink-0 rounded-full border border-border"
                      style={{
                        background: `linear-gradient(135deg, ${item.swatches.ink} 45%, ${item.swatches.accent} 100%)`,
                      }}
                    />
                  )}
                  <div className="min-w-0">
                    <div className="truncate text-xs font-medium text-paper">
                      {item.label}
                    </div>
                    <div className="truncate font-mono text-[10px] text-muted">
                      {item.subtitle}
                    </div>
                  </div>
                </div>
                {active && (
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-vermillion text-ink">
                    <Check size={12} />
                  </span>
                )}
              </div>

              <div className="flex items-center gap-1.5 pt-0.5">
                {[
                  item.swatches.ink,
                  item.swatches.surface,
                  item.swatches.accent,
                  item.swatches.accent2,
                  item.swatches.score,
                ].map((color, idx) => (
                  <span
                    key={`${item.id}-swatch-${idx}`}
                    title={color}
                    className="h-3 w-6 rounded-sm border border-border/70"
                    style={{ backgroundColor: color }}
                  />
                ))}
              </div>
            </button>
          );
        })}
      </div>

      {gptActive && (
        <div className="mt-4 space-y-4 border-t border-border pt-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex cursor-pointer items-center gap-2 text-xs text-paper">
              <input
                type="checkbox"
                checked={options.wallpaperEnabled}
                onChange={(e) =>
                  updateOptions({ wallpaperEnabled: e.target.checked })
                }
                className="h-3.5 w-3.5 accent-vermillion"
              />
              <Image size={13} className="text-muted" />
              <span>显示主题壁纸</span>
            </label>

            <div className="flex items-center gap-2 font-mono text-[11px] text-muted">
              <span>不透明度</span>
              <input
                type="range"
                min={WALLPAPER_OPACITY_MIN}
                max={WALLPAPER_OPACITY_MAX}
                step={0.01}
                disabled={!options.wallpaperEnabled}
                value={options.wallpaperOpacity}
                onChange={(e) =>
                  updateOptions({
                    wallpaperOpacity: clampWallpaperOpacity(
                      Number.parseFloat(e.target.value),
                    ),
                  })
                }
                className="w-28 accent-vermillion disabled:opacity-40"
              />
              <span className="w-9 text-right text-paper">
                {Math.round(options.wallpaperOpacity * 100)}%
              </span>
            </div>
          </div>

          <div className="space-y-2">
            <label className="flex cursor-pointer items-center gap-2 text-xs text-paper">
              <input
                type="checkbox"
                checked={options.mascotEnabled}
                onChange={(e) =>
                  updateOptions({ mascotEnabled: e.target.checked })
                }
                className="h-3.5 w-3.5 accent-vermillion"
              />
              <span>显示右下角 Q版 看板娘（点击可切换动作）</span>
            </label>

            {options.mascotEnabled && (
              <div className="flex flex-wrap gap-2 pt-1">
                {GPT_CHAN_POSES.map((pose) => {
                  const selected = options.mascotPose === pose.id;
                  return (
                    <button
                      key={pose.id}
                      type="button"
                      onClick={() => updateOptions({ mascotPose: pose.id })}
                      aria-pressed={selected}
                      className={`flex flex-col items-center gap-1 rounded-md border px-2 py-1.5 transition-colors ${
                        selected
                          ? "border-vermillion bg-surface-hover text-vermillion"
                          : "border-border text-muted hover:border-vermillion/70 hover:text-paper"
                      }`}
                    >
                      <img
                        src={pose.src}
                        alt={pose.label}
                        className="h-10 w-10 rounded object-contain"
                        loading="lazy"
                      />
                      <span className="font-mono text-[10px]">{pose.label}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <p className="font-mono text-[10px] leading-relaxed text-muted">
            立绘素材署名：ZipZipPipe（白龍娘/黑龍娘）、CrossPet / lokicorvus（CC
            BY-NC-SA 4.0）、GPT-Niang；参考{" "}
            <a
              href="https://genderswapai.com/zh-CN/ai-gijinka/gpt"
              target="_blank"
              rel="noreferrer"
              className="text-vermillion underline decoration-dotted underline-offset-2"
            >
              genderswapai.com/zh-CN/ai-gijinka/gpt
            </a>
            。详见 <code>public/custom-themes/gpt-chan/CREDITS.md</code>（非
            GPL-3.0 授权，仅限非商业合规使用）。
          </p>
        </div>
      )}
    </div>
  );
}

export default ThemeSelector;
