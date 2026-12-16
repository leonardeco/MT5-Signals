import React, { useMemo, useRef, useState } from 'react';
import type { EquityPoint } from '../cloud/useCloudBot';
import { money, signed, when } from '../cloud/format';

// La curva es lo único «memorable» de la pantalla: un trazo limpio, la línea de partida punteada y, al tocar o pasar el
// ratón, el valor exacto de ese momento. No lleva rejilla, ejes ni leyenda: la cifra y el periodo ya están encima.

const W = 640;
const H = 220;
const PAD_X = 4;
const PAD_Y = 18;

export const EquityCurve: React.FC<{ points: EquityPoint[]; positive: boolean }> = ({ points, positive }) => {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);

  const geo = useMemo(() => {
    const times = points.map((p) => new Date(p.t).getTime());
    const vals = points.map((p) => p.equity);
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const span = hi - lo || Math.max(Math.abs(hi) * 0.0005, 1);
    const t0 = times[0];
    const t1 = times[times.length - 1] || t0 + 1;
    const x = (t: number) => PAD_X + ((t - t0) / (t1 - t0 || 1)) * (W - 2 * PAD_X);
    const y = (v: number) => H - PAD_Y - ((v - lo) / span) * (H - 2 * PAD_Y);
    const xs = times.map(x);
    const ys = vals.map(y);
    const line = xs.map((px, i) => `${i ? 'L' : 'M'}${px.toFixed(1)},${ys[i].toFixed(1)}`).join('');
    const area = `${line}L${xs[xs.length - 1].toFixed(1)},${H}L${xs[0].toFixed(1)},${H}Z`;
    return { times, xs, ys, line, area, base: ys[0], lo, hi };
  }, [points]);

  const color = positive ? 'var(--gain)' : 'var(--loss)';
  const gradId = positive ? 'eq-gain' : 'eq-loss';

  const move = (clientX: number) => {
    const box = ref.current?.getBoundingClientRect();
    if (!box) return;
    const px = ((clientX - box.left) / box.width) * W;
    let best = 0;
    for (let i = 1; i < geo.xs.length; i++) if (Math.abs(geo.xs[i] - px) < Math.abs(geo.xs[best] - px)) best = i;
    setHover(best);
  };

  const idx = hover ?? points.length - 1;
  const cur = points[idx];
  const leftPct = (geo.xs[idx] / W) * 100;

  return (
    <div className="curve-wrap">
      {hover != null && (
        <div className="curve-tip" style={{ left: `${Math.min(86, Math.max(14, leftPct))}%` }}>
          <b>{money(cur.equity)}</b>
          {when(cur.t)} · {signed(cur.equity - points[0].equity)} desde el inicio
        </div>
      )}
      <svg
        ref={ref}
        className="curve"
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={`Curva de equidad: de ${money(points[0].equity)} a ${money(points[points.length - 1].equity)}`}
        onPointerMove={(e) => move(e.clientX)}
        onPointerDown={(e) => move(e.clientX)}
        onPointerLeave={() => setHover(null)}
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor={positive ? '#5FCFA0' : '#F27A72'} stopOpacity="0.28" />
            <stop offset="1" stopColor={positive ? '#5FCFA0' : '#F27A72'} stopOpacity="0" />
          </linearGradient>
        </defs>
        <line x1={PAD_X} x2={W - PAD_X} y1={geo.base} y2={geo.base} stroke="var(--line-strong)" strokeWidth="1" strokeDasharray="3 5" />
        <path d={geo.area} fill={`url(#${gradId})`} />
        <path d={geo.line} fill="none" stroke={color} strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        {hover != null && <line x1={geo.xs[idx]} x2={geo.xs[idx]} y1={PAD_Y / 2} y2={H} stroke="var(--text-3)" strokeWidth="1" vectorEffect="non-scaling-stroke" />}
      </svg>
      <span className="curve-dot" style={{ left: `${leftPct}%`, top: `${(geo.ys[idx] / H) * 100}%`, color }} />
    </div>
  );
};
