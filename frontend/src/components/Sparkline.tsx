import React from 'react';

interface SparklineProps {
  values: number[];
  color?: string;
  max?: number;
  height?: number;
  label?: string;
  unit?: string;
}

export const Sparkline: React.FC<SparklineProps> = ({
  values,
  color = '#22d3ee',
  max = 100,
  height = 44,
  label,
  unit = '%',
}) => {
  const width = 220;
  const latest = values.length > 0 ? values[values.length - 1] : null;
  const safeMax = Math.max(max, ...values, 1);

  const pts =
    values.length >= 2
      ? values
          .map((v, i) => {
            const x = (i / (values.length - 1)) * width;
            const y = height - 4 - (Math.min(Math.max(v, 0), safeMax) / safeMax) * (height - 8);
            return `${x.toFixed(1)},${y.toFixed(1)}`;
          })
          .join(' ')
      : values.length === 1
      ? `0,${(height - 4 - (values[0] / safeMax) * (height - 8)).toFixed(1)} ${width},${(
          height -
          4 -
          (values[0] / safeMax) * (height - 8)
        ).toFixed(1)}`
      : '';

  const areaPts = pts ? `0,${height} ${pts} ${width},${height}` : '';

  return (
    <div className="rounded-lg border border-slate-800/80 bg-[#0d121b] p-3">
      <div className="mb-1.5 flex items-center justify-between text-xs">
        <span className="text-slate-400">{label}</span>
        <span className="font-mono font-semibold tabular-nums text-slate-200">
          {latest !== null ? `${latest.toFixed(1)}${unit}` : '—'}
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-11 w-full overflow-visible">
        <defs>
          <linearGradient id={`grad-${label}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity="0.28" />
            <stop offset="100%" stopColor={color} stopOpacity="0.02" />
          </linearGradient>
        </defs>
        {areaPts && <polygon points={areaPts} fill={`url(#grad-${label})`} />}
        {pts && (
          <polyline
            fill="none"
            stroke={color}
            strokeWidth="1.75"
            strokeLinecap="round"
            strokeLinejoin="round"
            points={pts}
          />
        )}
      </svg>
    </div>
  );
};
