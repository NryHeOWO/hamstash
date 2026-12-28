export interface MultiSourceMeta {
  id: string;
  label: string;
  rate_limit_cooldown_ms: number | null;
}

export interface MultiSourceStatus {
  id: string;
  label: string;
  ok: boolean;
  count: number;
  error: string | null;
  has_more: boolean;
  rate_limit_cooldown_ms: number | null;
}

interface MultiSourceBarProps {
  mode: "single" | "multi";
  onModeChange: (mode: "single" | "multi") => void;
  sources: MultiSourceMeta[];
  selectedSources: string[];
  onToggleSource: (sourceId: string) => void;
  statuses: MultiSourceStatus[];
  disabled?: boolean;
}

export default function MultiSourceBar({
  mode,
  onModeChange,
  sources,
  selectedSources,
  onToggleSource,
  statuses,
  disabled = false,
}: MultiSourceBarProps) {
  const statusMap = new Map(statuses.map((s) => [s.id, s]));

  return (
    <div className="mb-3 flex flex-col gap-2 rounded-md border border-border bg-surface p-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="inline-flex rounded border border-border bg-ink p-0.5 font-mono text-xs">
          <button
            type="button"
            disabled={disabled}
            onClick={() => onModeChange("single")}
            className={`rounded px-2.5 py-1 transition-colors disabled:opacity-50 ${
              mode === "single"
                ? "bg-vermillion text-ink"
                : "text-muted hover:text-paper"
            }`}
          >
            單站
          </button>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onModeChange("multi")}
            className={`rounded px-2.5 py-1 transition-colors disabled:opacity-50 ${
              mode === "multi"
                ? "bg-vermillion text-ink"
                : "text-muted hover:text-paper"
            }`}
          >
            多站合併
          </button>
        </div>

        {mode === "multi" && (
          <span className="font-mono text-[11px] text-muted">
            並發查詢所選資源站，按 btih 自動去重；訂閱規則請切換回單一資源站建立
          </span>
        )}
      </div>

      {mode === "multi" && (
        <div className="flex flex-wrap items-center gap-2">
          {sources.map((src) => {
            const checked = selectedSources.includes(src.id);
            const status = statusMap.get(src.id);
            return (
              <label
                key={src.id}
                className={`flex cursor-pointer items-center gap-1.5 rounded border px-2.5 py-1 font-mono text-[11px] transition-colors ${
                  checked
                    ? "border-vermillion/60 bg-ink text-paper"
                    : "border-border bg-ink/50 text-muted hover:border-border"
                }`}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={disabled}
                  onChange={() => onToggleSource(src.id)}
                  className="h-3.5 w-3.5 accent-vermillion"
                />
                <span>{src.label}</span>
                {src.rate_limit_cooldown_ms !== null && (
                  <span
                    className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-400"
                    title={`此站點有防刷限流，搜尋後冷卻 ${Math.ceil(src.rate_limit_cooldown_ms / 1000)} 秒`}
                  >
                    冷卻 {Math.ceil(src.rate_limit_cooldown_ms / 1000)}s
                  </span>
                )}
                {status &&
                  (status.ok ? (
                    <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-400">
                      {status.count} 筆
                    </span>
                  ) : (
                    <span
                      className="rounded bg-red-500/15 px-1.5 py-0.5 text-[10px] text-red-400"
                      title={status.error ?? "查詢失敗"}
                    >
                      失敗
                    </span>
                  ))}
              </label>
            );
          })}
        </div>
      )}
    </div>
  );
}
