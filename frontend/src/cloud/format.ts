// Formatos y nombres comunes de las vistas de la nube. Todo en español de Colombia: miles con punto, decimales con coma.

export const money = (n?: number | null, digits = 2) =>
  n == null || Number.isNaN(n) ? '—' : n.toLocaleString('es-CO', { minimumFractionDigits: digits, maximumFractionDigits: digits });

/** +1.234,50 / −980,00 (con el signo menos tipográfico, que se lee mejor que el guion). */
export const signed = (n?: number | null, digits = 2) => {
  if (n == null || Number.isNaN(n)) return '—';
  const body = money(Math.abs(n), digits);
  return n > 0 ? `+${body}` : n < 0 ? `−${body}` : body;
};

export const pct = (n?: number | null, digits = 2) => (n == null ? '—' : `${signed(n, digits)} %`);
export const fmtR = (r?: number | null) => (r == null ? '—' : `${signed(r, 2)} R`);

export const tone = (n?: number | null): 'gain' | 'loss' | '' => ((n ?? 0) > 0 ? 'gain' : (n ?? 0) < 0 ? 'loss' : '');

export const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString('es-CO', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '—';

export function ago(iso?: string | null): { minutes: number; text: string } {
  if (!iso) return { minutes: Infinity, text: 'nunca' };
  const minutes = (Date.now() - new Date(iso).getTime()) / 60000;
  if (minutes < 1) return { minutes, text: 'hace menos de 1 min' };
  if (minutes < 60) return { minutes, text: `hace ${Math.round(minutes)} min` };
  if (minutes < 48 * 60) return { minutes, text: `hace ${Math.round(minutes / 60)} h` };
  return { minutes, text: `hace ${Math.round(minutes / 1440)} días` };
}

export const STAGE_LABEL: Record<string, string> = {
  SOMBRA: 'En sombra',
  ENSAYO_DEMO: 'Ensayo en demo',
  REAL_MICRO: 'Real al 0,25 %',
  REAL: 'Real al 1 %',
};
export const STAGE_CHIP: Record<string, string> = {
  SOMBRA: '',
  ENSAYO_DEMO: 'chip-brass',
  REAL_MICRO: 'chip-warn',
  REAL: 'chip-gain',
};

export const STRATEGY_SHORT: Record<string, string> = { MOTOR: 'Motor intradía', 'H-B': 'H-B (tendencia de 12 meses)' };
export const SIDE_LABEL = (s: string) => (s === 'BUY' ? 'compra' : s === 'SELL' ? 'venta' : s.toLowerCase());

/** Operaciones necesarias para poder decidir (mismos valores que el aviso de Telegram). */
export const DECISION_SAMPLE: Record<string, number> = { MOTOR: 85, 'H-B': 30 };

/** Colombia es UTC−5 todo el año: el motor intradía opera de lunes a viernes, de 02:00 a 16:00. */
export function colombiaSessionOpen(now = new Date()): boolean {
  const col = new Date(now.getTime() + now.getTimezoneOffset() * 60_000 - 5 * 3600_000);
  const day = col.getDay();
  return day >= 1 && day <= 5 && col.getHours() >= 2 && col.getHours() < 16;
}
