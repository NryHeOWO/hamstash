export interface DailyTrendPoint {
  date: string;
  count: number;
}

export interface WatchStatusDistribution {
  unwatched: number;
  watching: number;
  completed: number;
  unknown: number;
}

export interface NamedCount {
  name: string;
  count: number;
}

export function DailyTrendChart({ data }: { data: DailyTrendPoint[] }) {
  const maxCount = Math.max(1, ...data.map((d) => d.count));
  const width = 600;
  const height = 160;
  const padLeft = 28;
  const padRight = 10;
  const padTop = 14;
  const padBottom = 26;
  const chartW = width - padLeft - padRight;
  const chartH = height - padTop - padBottom;
  const slotW = data.length > 0 ? chartW / data.length : chartW;
  const barW = Math.max(3, slotW - 4);

  const firstLabel = data[0]?.date.slice(5) ?? "";
  const midLabel = data[Math.floor(data.length / 2)]?.date.slice(5) ?? "";
  const lastLabel = data[data.length - 1]?.date.slice(5) ?? "";

  return (
    <div className="w-full overflow-x-auto">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-[168px] w-full min-w-[320px] select-none"
        role="img"
        aria-label="近 30 天觀看趨勢"
      >
        <line
          x1={padLeft}
          y1={padTop}
          x2={width - padRight}
          y2={padTop}
          stroke="currentColor"
          strokeDasharray="3 4"
          className="text-border"
        />
        <line
          x1={padLeft}
          y1={padTop + chartH}
          x2={width - padRight}
          y2={padTop + chartH}
          stroke="currentColor"
          className="text-border"
        />
        <text
          x={padLeft - 6}
          y={padTop + 4}
          textAnchor="end"
          fontSize="10"
          className="fill-muted"
        >
          {maxCount}
        </text>
        <text
          x={padLeft - 6}
          y={padTop + chartH + 3}
          textAnchor="end"
          fontSize="10"
          className="fill-muted"
        >
          0
        </text>

        {data.map((point, idx) => {
          const x = padLeft + idx * slotW + (slotW - barW) / 2;
          const rawH = (point.count / maxCount) * chartH;
          const barH = point.count > 0 ? Math.max(4, rawH) : 2;
          const y = padTop + chartH - barH;
          return (
            <g key={point.date}>
              <rect
                x={x}
                y={y}
                width={barW}
                height={barH}
                rx={2}
                className={point.count > 0 ? "fill-vermillion transition-opacity hover:opacity-80" : "fill-border/70"}
              >
                <title>{`${point.date}：${point.count} 集`}</title>
              </rect>
            </g>
          );
        })}

        <text x={padLeft} y={height - 6} fontSize="10" className="fill-muted">
          {firstLabel}
        </text>
        <text x={padLeft + chartW / 2} y={height - 6} textAnchor="middle" fontSize="10" className="fill-muted">
          {midLabel}
        </text>
        <text x={width - padRight} y={height - 6} textAnchor="end" fontSize="10" className="fill-muted">
          {lastLabel}
        </text>
      </svg>
    </div>
  );
}

export function WatchStatusDonut({
  distribution,
  completionRate,
}: {
  distribution: WatchStatusDistribution;
  completionRate: number;
}) {
  const segments = [
    { key: "completed", label: "已看完", value: distribution.completed, strokeClass: "stroke-vermillion", dotClass: "bg-vermillion" },
    { key: "watching", label: "觀看中", value: distribution.watching, strokeClass: "stroke-gold", dotClass: "bg-gold" },
    { key: "unwatched", label: "未觀看", value: distribution.unwatched, strokeClass: "stroke-muted", dotClass: "bg-muted" },
    { key: "unknown", label: "未掃描", value: distribution.unknown, strokeClass: "stroke-border", dotClass: "bg-border" },
  ];

  const total = segments.reduce((sum, s) => sum + s.value, 0);
  const size = 144;
  const strokeWidth = 18;
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;

  let offset = 0;

  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row sm:gap-6">
      <div className="relative h-36 w-36 shrink-0">
        <svg viewBox={`0 0 ${size} ${size}`} className="h-full w-full -rotate-90" role="img" aria-label="觀看狀態分布">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            strokeWidth={strokeWidth}
            className="stroke-surface-hover"
          />
          {total > 0 &&
            segments.map((seg) => {
              if (seg.value <= 0) return null;
              const dash = (seg.value / total) * circumference;
              const currentOffset = offset;
              offset += dash;
              return (
                <circle
                  key={seg.key}
                  cx={size / 2}
                  cy={size / 2}
                  r={radius}
                  fill="none"
                  strokeWidth={strokeWidth}
                  strokeDasharray={`${dash} ${circumference - dash}`}
                  strokeDashoffset={-currentOffset}
                  className={seg.strokeClass}
                >
                  <title>{`${seg.label}：${seg.value} 部`}</title>
                </circle>
              );
            })}
        </svg>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
          <span className="font-display text-xl font-semibold text-paper">
            {completionRate.toFixed(1)}%
          </span>
          <span className="text-[11px] text-muted">完成率</span>
        </div>
      </div>

      <div className="grid w-full grid-cols-2 gap-x-4 gap-y-2.5 sm:grid-cols-1">
        {segments.map((seg) => {
          const pct = total > 0 ? Math.round((seg.value / total) * 100) : 0;
          return (
            <div key={seg.key} className="flex items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 text-paper">
                <span className={`h-2.5 w-2.5 rounded-full ${seg.dotClass}`} />
                <span>{seg.label}</span>
              </div>
              <span className="font-mono text-muted">
                {seg.value} ({pct}%)
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function HorizontalBarList({
  items,
  emptyText = "暫無資料",
  accent = "vermillion",
}: {
  items: NamedCount[];
  emptyText?: string;
  accent?: "vermillion" | "gold";
}) {
  if (items.length === 0) {
    return <p className="py-4 text-center text-xs text-muted">{emptyText}</p>;
  }

  const maxCount = Math.max(1, ...items.map((item) => item.count));
  const barClass = accent === "gold" ? "bg-gold" : "bg-vermillion";

  return (
    <div className="space-y-2.5">
      {items.map((item) => {
        const widthPct = Math.max(4, (item.count / maxCount) * 100);
        return (
          <div key={item.name} className="space-y-1">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="truncate text-paper" title={item.name}>
                {item.name}
              </span>
              <span className="shrink-0 font-mono text-muted">{item.count}</span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-hover">
              <div
                className={`h-full rounded-full ${barClass} transition-all duration-300`}
                style={{ width: `${widthPct}%` }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}
