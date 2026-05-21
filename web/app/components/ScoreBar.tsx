type Props = {
  label: string;
  value: number; // 0-100
  color: string; // hex
  title?: string;
};

export function ScoreBar({ label, value, color, title }: Props) {
  const pct = Math.max(0, Math.min(100, value));
  return (
    <div className="flex items-center gap-2 text-[11px]" title={title}>
      <span className="font-mono text-muted w-16 shrink-0 uppercase tracking-wide">{label}</span>
      <div className="relative h-1.5 flex-1 rounded-full bg-edge overflow-hidden">
        <div
          className="absolute inset-y-0 left-0 rounded-full transition-[width] duration-500"
          style={{ width: `${pct}%`, background: color }}
        />
      </div>
      <span className="font-mono tabular-nums w-8 text-right" style={{ color }}>
        {Math.round(pct)}
      </span>
    </div>
  );
}
