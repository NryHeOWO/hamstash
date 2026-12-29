import { useMemo, useState } from "react";
import { CheckCircle2, Loader2, Plus, RotateCcw, Save, X } from "lucide-react";
import {
  DANMAKU_STYLE_PRESETS,
  DEFAULT_DANMAKU_STYLE,
  QUICK_DANMAKU_FONTS,
  applyDanmakuPreset,
  parseBlockedKeywordsInput,
  type DanmakuFixedMode,
  type DanmakuOverflowMode,
  type DanmakuStyleConfig,
} from "../danmakuStyle";
import { btnGhost, control, seg, segOff, segOn } from "../../pages/library/ui";

export interface DanmakuStylePanelProps {
  value: DanmakuStyleConfig;
  onChange: (next: DanmakuStyleConfig) => void;
  disabled?: boolean;
  compact?: boolean;
  onSaveGlobalDefaults?: (style: DanmakuStyleConfig) => Promise<void>;
}

function buildPreviewShadow(outline: number, shadow: number): string {
  const shadows: string[] = [];
  const o = Math.max(0, Math.min(4, outline));
  if (o > 0) {
    const px = Number((o * 0.8).toFixed(2));
    const offsets: [number, number][] = [
      [-px, -px],
      [px, -px],
      [-px, px],
      [px, px],
      [-px, 0],
      [px, 0],
      [0, -px],
      [0, px],
    ];
    for (const [dx, dy] of offsets) {
      shadows.push(`${dx}px ${dy}px 0 rgba(0, 0, 0, 0.92)`);
    }
  }
  const s = Math.max(0, Math.min(3, shadow));
  if (s > 0) {
    const spx = Number((s * 1.1).toFixed(2));
    shadows.push(`${spx}px ${spx}px ${spx}px rgba(0, 0, 0, 0.85)`);
  }
  return shadows.length > 0 ? shadows.join(", ") : "none";
}

function SliderField({
  label,
  valueText,
  min,
  max,
  step,
  value,
  disabled,
  onChange,
}: {
  label: string;
  valueText: string;
  min: number;
  max: number;
  step: number;
  value: number;
  disabled?: boolean;
  onChange: (val: number) => void;
}) {
  return (
    <label className="flex flex-col gap-1 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="text-muted">{label}</span>
        <span className="font-mono text-[11px] text-paper">{valueText}</span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(Number(event.target.value))}
        className="accent-vermillion"
      />
    </label>
  );
}

const OVERFLOW_OPTIONS: { value: DanmakuOverflowMode; label: string }[] = [
  { value: "drop", label: "丟棄超額防重疊" },
  { value: "overlap", label: "允許重疊" },
];

const TOP_MODE_OPTIONS: { value: DanmakuFixedMode; label: string }[] = [
  { value: "keep", label: "保留" },
  { value: "scroll", label: "轉滾動" },
  { value: "hide", label: "隱藏" },
];

const BOTTOM_MODE_OPTIONS: { value: DanmakuFixedMode; label: string }[] = [
  { value: "hide", label: "隱藏" },
  { value: "scroll", label: "轉滾動" },
  { value: "keep", label: "保留" },
];

export function DanmakuStylePanel({
  value,
  onChange,
  disabled = false,
  compact = false,
  onSaveGlobalDefaults,
}: DanmakuStylePanelProps) {
  const [keywordInput, setKeywordInput] = useState("");
  const [savingGlobal, setSavingGlobal] = useState(false);
  const [saveNotice, setSaveNotice] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const patch = (partial: Partial<DanmakuStyleConfig>) => {
    setSaveNotice(null);
    setSaveError(null);
    onChange({ ...value, ...partial });
  };

  const previewFontSize = Math.max(12, Math.round(value.font_size * 0.56));
  const previewShadow = useMemo(
    () => buildPreviewShadow(value.outline, value.shadow),
    [value.outline, value.shadow],
  );
  const previewMarginTop = Math.min(28, Math.round(value.margin_top * 0.35));
  const previewLineGap = Math.max(2, Math.round((value.line_height_scale - 1) * previewFontSize));

  const addKeywords = () => {
    const tokens = parseBlockedKeywordsInput(keywordInput);
    if (tokens.length === 0) return;
    const merged = parseBlockedKeywordsInput([...value.blocked_keywords, ...tokens].join("\n"));
    patch({ blocked_keywords: merged });
    setKeywordInput("");
  };

  const removeKeyword = (target: string) => {
    const cf = target.toLowerCase();
    patch({
      blocked_keywords: value.blocked_keywords.filter((item) => item.toLowerCase() !== cf),
    });
  };

  const handleSaveGlobal = async () => {
    if (!onSaveGlobalDefaults || savingGlobal || disabled) return;
    setSavingGlobal(true);
    setSaveNotice(null);
    setSaveError(null);
    try {
      await onSaveGlobalDefaults(value);
      setSaveNotice("已存為全域預設");
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "儲存預設失敗");
    } finally {
      setSavingGlobal(false);
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {/* Live preview banner */}
      <div className="relative h-28 overflow-hidden rounded-lg border border-border bg-gradient-to-br from-slate-900 via-zinc-900 to-slate-950">
        <div
          className="pointer-events-none absolute inset-x-0 top-0 border-b border-dashed border-white/25 bg-white/[0.04]"
          style={{ height: `${value.screen_area}%` }}
        />
        <div
          className="pointer-events-none absolute inset-x-3 flex flex-col"
          style={{
            top: `${Math.max(4, previewMarginTop)}px`,
            gap: `${previewLineGap}px`,
            fontFamily: value.font_name || "Microsoft JhengHei",
            fontWeight: value.bold ? 700 : 400,
            fontSize: `${previewFontSize}px`,
            lineHeight: 1.15,
            opacity: value.opacity / 100,
            textShadow: previewShadow,
          }}
        >
          <div className="truncate pl-2 text-white">
            前方高能！！這段作畫神回 ✨
          </div>
          <div
            className="truncate pl-16"
            style={{ color: value.allow_color ? "#ffd166" : "#ffffff" }}
          >
            名場面來了 1080p 彈幕護體
          </div>
        </div>
        <div className="pointer-events-none absolute bottom-1.5 right-2 rounded bg-black/55 px-2 py-0.5 font-mono text-[10px] text-white/80">
          {value.font_size}px · {value.scroll_duration}s · 區域 {value.screen_area}% · 密度{" "}
          {value.density_percent}%
        </div>
      </div>

      {/* Presets & actions */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {DANMAKU_STYLE_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              disabled={disabled}
              title={preset.description}
              onClick={() => {
                setSaveNotice(null);
                setSaveError(null);
                onChange(applyDanmakuPreset(value, preset.id));
              }}
              className={btnGhost}
            >
              {preset.label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            disabled={disabled}
            onClick={() => {
              setSaveNotice(null);
              setSaveError(null);
              onChange({ ...DEFAULT_DANMAKU_STYLE, blocked_keywords: [] });
            }}
            className={btnGhost}
          >
            <RotateCcw size={12} />
            重設預設值
          </button>
          {onSaveGlobalDefaults && (
            <button
              type="button"
              disabled={disabled || savingGlobal}
              onClick={() => void handleSaveGlobal()}
              className="inline-flex items-center gap-1 rounded-md border border-vermillion px-2.5 py-1 font-mono text-[11px] text-vermillion transition-colors hover:bg-vermillion hover:text-ink disabled:opacity-40"
            >
              {savingGlobal ? <Loader2 size={12} className="animate-spin" /> : <Save size={12} />}
              儲存為全域預設
            </button>
          )}
        </div>
      </div>

      {saveNotice && (
        <p className="flex items-center gap-1 font-mono text-[11px] text-gold">
          <CheckCircle2 size={12} />
          {saveNotice}
        </p>
      )}
      {saveError && <p className="font-mono text-[11px] text-vermillion">{saveError}</p>}

      {/* Scrollable 3-section controls */}
      <div className={`space-y-3 ${compact ? "max-h-[40vh] overflow-y-auto pr-1" : ""}`}>
        {/* Section 1: Text & Outline */}
        <div className="rounded-lg border border-border bg-ink/30 p-3">
          <h4 className="mb-2.5 text-xs font-medium text-paper">文字與外框</h4>
          <div className="space-y-3">
            <div className="flex flex-wrap items-end gap-2">
              <label className="flex min-w-44 flex-1 flex-col gap-1 text-xs text-muted">
                字體名稱
                <input
                  type="text"
                  value={value.font_name}
                  disabled={disabled}
                  onChange={(event) => patch({ font_name: event.target.value })}
                  placeholder="Microsoft JhengHei"
                  className={control}
                />
              </label>
              <label className="flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-border bg-surface px-2.5 text-xs text-paper">
                <input
                  type="checkbox"
                  checked={value.bold}
                  disabled={disabled}
                  onChange={(event) => patch({ bold: event.target.checked })}
                  className="accent-vermillion"
                />
                粗體
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-muted">常用字體：</span>
              {QUICK_DANMAKU_FONTS.map((font) => (
                <button
                  key={font}
                  type="button"
                  disabled={disabled}
                  onClick={() => patch({ font_name: font })}
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] transition-colors ${
                    value.font_name === font
                      ? "border-vermillion bg-vermillion/15 text-vermillion"
                      : "border-border bg-surface text-muted hover:border-vermillion/60 hover:text-paper"
                  }`}
                >
                  {font}
                </button>
              ))}
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <SliderField
                label="字號"
                valueText={`${value.font_size}px`}
                min={18}
                max={60}
                step={1}
                value={value.font_size}
                disabled={disabled}
                onChange={(font_size) => patch({ font_size })}
              />
              <SliderField
                label="描邊"
                valueText={`${value.outline.toFixed(1)}px`}
                min={0}
                max={4}
                step={0.5}
                value={value.outline}
                disabled={disabled}
                onChange={(outline) => patch({ outline })}
              />
              <SliderField
                label="陰影"
                valueText={`${value.shadow.toFixed(1)}px`}
                min={0}
                max={3}
                step={0.5}
                value={value.shadow}
                disabled={disabled}
                onChange={(shadow) => patch({ shadow })}
              />
              <SliderField
                label="不透明度"
                valueText={`${value.opacity}%`}
                min={10}
                max={100}
                step={5}
                value={value.opacity}
                disabled={disabled}
                onChange={(opacity) => patch({ opacity })}
              />
            </div>
          </div>
        </div>

        {/* Section 2: Layout & Motion */}
        <div className="rounded-lg border border-border bg-ink/30 p-3">
          <h4 className="mb-2.5 text-xs font-medium text-paper">排版與動態</h4>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <SliderField
              label="滾動時間"
              valueText={`${value.scroll_duration.toFixed(1)}s`}
              min={6}
              max={24}
              step={0.5}
              value={value.scroll_duration}
              disabled={disabled}
              onChange={(scroll_duration) => patch({ scroll_duration })}
            />
            <SliderField
              label="固定彈幕時間"
              valueText={`${value.fixed_duration.toFixed(1)}s`}
              min={2}
              max={8}
              step={0.5}
              value={value.fixed_duration}
              disabled={disabled}
              onChange={(fixed_duration) => patch({ fixed_duration })}
            />
            <SliderField
              label="畫面覆蓋比例"
              valueText={`${value.screen_area}%`}
              min={20}
              max={100}
              step={5}
              value={value.screen_area}
              disabled={disabled}
              onChange={(screen_area) => patch({ screen_area })}
            />
            <SliderField
              label="行距倍率"
              valueText={`${value.line_height_scale.toFixed(2)}x`}
              min={1}
              max={1.6}
              step={0.05}
              value={value.line_height_scale}
              disabled={disabled}
              onChange={(line_height_scale) => patch({ line_height_scale })}
            />
            <SliderField
              label="水平安全間距"
              valueText={`${value.horizontal_gap}px`}
              min={20}
              max={140}
              step={5}
              value={value.horizontal_gap}
              disabled={disabled}
              onChange={(horizontal_gap) => patch({ horizontal_gap })}
            />
            <SliderField
              label="頂部留白"
              valueText={`${value.margin_top}px`}
              min={0}
              max={100}
              step={2}
              value={value.margin_top}
              disabled={disabled}
              onChange={(margin_top) => patch({ margin_top })}
            />
          </div>
        </div>

        {/* Section 3: Density & Filtering */}
        <div className="rounded-lg border border-border bg-ink/30 p-3">
          <h4 className="mb-2.5 text-xs font-medium text-paper">密度與過濾</h4>
          <div className="space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <SliderField
                label="彈幕密度"
                valueText={value.density_percent === 100 ? "100%（不抽稀）" : `${value.density_percent}%`}
                min={10}
                max={100}
                step={5}
                value={value.density_percent}
                disabled={disabled}
                onChange={(density_percent) => patch({ density_percent })}
              />
              <SliderField
                label="刷屏去重視窗"
                valueText={value.dedup_window_sec <= 0 ? "關閉" : `${value.dedup_window_sec.toFixed(1)}s`}
                min={0}
                max={10}
                step={0.5}
                value={value.dedup_window_sec}
                disabled={disabled}
                onChange={(dedup_window_sec) => patch({ dedup_window_sec })}
              />
            </div>

            <div className="flex flex-wrap items-center gap-4">
              <div className="flex items-center gap-2">
                <span className="text-muted">軌道滿載</span>
                <div className={seg}>
                  {OVERFLOW_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      disabled={disabled}
                      onClick={() => patch({ overflow_mode: opt.value })}
                      className={value.overflow_mode === opt.value ? segOn : segOff}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-muted">頂部彈幕</span>
                <div className={seg}>
                  {TOP_MODE_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      disabled={disabled}
                      onClick={() => patch({ top_mode: opt.value })}
                      className={value.top_mode === opt.value ? segOn : segOff}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-muted">底部彈幕</span>
                <div className={seg}>
                  {BOTTOM_MODE_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      disabled={disabled}
                      onClick={() => patch({ bottom_mode: opt.value })}
                      className={value.bottom_mode === opt.value ? segOn : segOff}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
              <label className="flex cursor-pointer items-center gap-1.5 text-paper">
                <input
                  type="checkbox"
                  checked={value.allow_color}
                  disabled={disabled}
                  onChange={(event) => patch({ allow_color: event.target.checked })}
                  className="accent-vermillion"
                />
                保留彩色彈幕
              </label>
            </div>

            <div className="space-y-2 border-t border-border/60 pt-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-muted">屏蔽關鍵字（不分大小寫，支援逗號或換行批次貼上）</span>
                {value.blocked_keywords.length > 0 && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => patch({ blocked_keywords: [] })}
                    className="ml-auto font-mono text-[11px] text-muted hover:text-vermillion"
                  >
                    清空 ({value.blocked_keywords.length})
                  </button>
                )}
              </div>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={keywordInput}
                  disabled={disabled}
                  onChange={(event) => setKeywordInput(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      addKeywords();
                    }
                  }}
                  placeholder="輸入關鍵字後按 Enter 或點擊新增"
                  className={`${control} flex-1`}
                />
                <button
                  type="button"
                  disabled={disabled || !keywordInput.trim()}
                  onClick={addKeywords}
                  className={btnGhost}
                >
                  <Plus size={12} />
                  新增
                </button>
              </div>
              {value.blocked_keywords.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {value.blocked_keywords.map((kw) => (
                    <span
                      key={kw}
                      className="inline-flex items-center gap-1 rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11px] text-paper"
                    >
                      {kw}
                      <button
                        type="button"
                        aria-label={`移除關鍵字 ${kw}`}
                        disabled={disabled}
                        onClick={() => removeKeyword(kw)}
                        className="text-muted hover:text-vermillion"
                      >
                        <X size={11} />
                      </button>
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default DanmakuStylePanel;
