import { useId } from 'react';

interface BrandMarkProps {
  size?: number;
}

export function BrandMark({ size = 44 }: BrandMarkProps) {
  const id = useId().replace(/:/g, '');
  const bg = `bm-bg-${id}`;
  const rim = `bm-rim-${id}`;
  const up = `bm-up-${id}`;
  const down = `bm-down-${id}`;
  const glow = `bm-glow-${id}`;

  return (
    <svg width={size} height={size} viewBox="0 0 48 48" role="img" aria-label="MT5 Señales">
      <defs>
        <linearGradient id={bg} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#1B2A30" />
          <stop offset="1" stopColor="#0C1114" />
        </linearGradient>
        <linearGradient id={rim} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#D9B36B" />
          <stop offset="0.6" stopColor="#E7C380" stopOpacity="0.7" />
          <stop offset="1" stopColor="#D9B36B" stopOpacity="0.3" />
        </linearGradient>
        <linearGradient id={up} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#5FCFA0" />
          <stop offset="1" stopColor="#5FCFA0" />
        </linearGradient>
        <linearGradient id={down} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#F27A72" />
          <stop offset="1" stopColor="#D9605A" />
        </linearGradient>
        <radialGradient id={glow} cx="0.8" cy="0.18" r="0.55">
          <stop offset="0" stopColor="#D9B36B" stopOpacity="0.4" />
          <stop offset="1" stopColor="#D9B36B" stopOpacity="0" />
        </radialGradient>
      </defs>

      <rect x="0.75" y="0.75" width="46.5" height="46.5" rx="12" fill={`url(#${bg})`} stroke={`url(#${rim})`} strokeWidth="1.5" />
      <rect x="0.75" y="0.75" width="46.5" height="46.5" rx="12" fill={`url(#${glow})`} />

      <path d="M8 40 H40" stroke="#52636C" strokeWidth="1.2" strokeLinecap="round" />

      <path d="M13 24 V37" stroke="#5FCFA0" strokeWidth="2" strokeLinecap="round" />
      <rect x="9.5" y="27" width="7" height="8" rx="1.8" fill={`url(#${up})`} />

      <path d="M23 16 V33" stroke="#F27A72" strokeWidth="2" strokeLinecap="round" />
      <rect x="19.5" y="19" width="7" height="10" rx="1.8" fill={`url(#${down})`} />

      <path d="M33 12 V31" stroke="#5FCFA0" strokeWidth="2" strokeLinecap="round" />
      <rect x="29.5" y="14.5" width="7" height="13.5" rx="1.8" fill={`url(#${up})`} />

      <circle cx="39.5" cy="8.5" r="5.2" fill="none" stroke="#D9B36B" strokeOpacity="0.45" strokeWidth="1.2" />
      <circle cx="39.5" cy="8.5" r="2.6" fill="#D9B36B" />
      <circle cx="39.5" cy="8.5" r="1.1" fill="#EAF0F2" />
    </svg>
  );
}
