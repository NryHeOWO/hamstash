import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { useTheme } from "../../theme/ThemeContext";
import {
  GPT_CHAN_POSES,
  THEME_OPTIONS_EVENT,
  THEME_OPTIONS_KEY,
  getThemeDefinition,
  isGptChanTheme,
  loadThemeOptions,
  saveThemeOptions,
  type ThemeOptions,
} from "./registry";

const AVATAR_SRC = "/custom-themes/gpt-chan/avatar-niang.webp";

export function GptChanBackdropAndMascot() {
  const { theme } = useTheme();
  const [options, setOptions] = useState<ThemeOptions>(() => loadThemeOptions());
  const [collapsed, setCollapsed] = useState(false);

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

  if (!isGptChanTheme(theme)) {
    return null;
  }

  const def = getThemeDefinition(theme);
  const currentPoseIndex = Math.max(
    0,
    GPT_CHAN_POSES.findIndex((p) => p.id === options.mascotPose),
  );
  const currentPose = GPT_CHAN_POSES[currentPoseIndex] ?? GPT_CHAN_POSES[0];

  const handleCyclePose = () => {
    const nextPose = GPT_CHAN_POSES[(currentPoseIndex + 1) % GPT_CHAN_POSES.length];
    const updated = saveThemeOptions({ mascotPose: nextPose.id });
    setOptions(updated);
  };

  return (
    <>
      <div
        aria-hidden="true"
        className="gpt-chan-backdrop-aura pointer-events-none fixed inset-0 -z-10 h-screen w-screen select-none overflow-hidden"
      >
        {options.wallpaperEnabled && def?.wallpaper && (
          <img
            src={def.wallpaper}
            alt=""
            className="h-full w-full object-cover object-top transition-opacity duration-300"
            style={{ opacity: options.wallpaperOpacity, objectPosition: "center top" }}
          />
        )}
      </div>

      {options.mascotEnabled && (
        <div className="fixed right-4 bottom-4 z-30 flex flex-col items-end">
          {collapsed ? (
            <button
              type="button"
              onClick={() => setCollapsed(false)}
              title="展开 GPT娘 看板娘"
              aria-label="展开 GPT娘 看板娘"
              className="flex items-center gap-1.5 rounded-full border border-border bg-surface py-1 pr-2.5 pl-1 text-paper shadow-md transition-colors hover:border-vermillion hover:bg-surface-hover"
            >
              <img
                src={AVATAR_SRC}
                alt="GPT娘"
                className="h-7 w-7 rounded-full object-cover object-top"
              />
              <span className="font-mono text-[10px]">GPT娘</span>
              <ChevronUp size={12} className="text-muted" />
            </button>
          ) : (
            <div className="group relative flex flex-col items-end">
              <button
                type="button"
                onClick={() => setCollapsed(true)}
                title="收起看板娘"
                aria-label="收起看板娘"
                className="mb-1 flex items-center gap-0.5 rounded-full border border-border bg-surface px-1.5 py-0.5 font-mono text-[10px] text-muted opacity-70 shadow-sm transition-opacity hover:border-vermillion hover:text-paper hover:opacity-100"
              >
                <span>{currentPose.label}</span>
                <ChevronDown size={11} />
              </button>
              <button
                type="button"
                onClick={handleCyclePose}
                title={`点击切换动作（当前：${currentPose.label}）`}
                aria-label={`点击切换 GPT娘 动作，当前：${currentPose.label}`}
                className="gpt-chan-mascot-float cursor-pointer border-0 bg-transparent p-0 drop-shadow-md transition-transform hover:scale-105 focus:outline-none"
              >
                <img
                  src={currentPose.src}
                  alt={`GPT娘 ${currentPose.label}`}
                  className="h-24 w-24 select-none object-contain sm:h-28 sm:w-28"
                  draggable={false}
                />
              </button>
            </div>
          )}
        </div>
      )}
    </>
  );
}

export default GptChanBackdropAndMascot;
