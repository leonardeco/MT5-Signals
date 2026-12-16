// GET /api/bot — lo que ve la web o el celular (usuario autenticado): último estado sincronizado, historial y curva.
// Funciona aunque el PC esté apagado: muestra lo último que el motor envió y cuándo.
import { db, ensureSchema, resolveUser } from './_lib.js';

function stats(rows) {
  // Un plan = sus patas (group_id). La R de cada pata es sobre su propio riesgo, así que la del plan es el promedio
  // ponderado por volumen (igual que journal.plans en el motor); sumarlas duplicaba la R de los planes de dos patas.
  const plans = new Map();
  for (const t of rows) {
    if (t.status !== 'CLOSED' || t.r_multiple == null) continue;
    const key = `${t.strategy || 'MOTOR'}:${t.group_id || t.ticket}`;
    const p = plans.get(key) || { strategy: t.strategy || 'MOTOR', num: 0, den: 0, r: 0 };
    const vol = Number(t.volume) || 0;
    p.num += Number(t.r_multiple) * vol;
    p.den += vol;
    p.r = p.den ? p.num / p.den : Number(t.r_multiple);
    plans.set(key, p);
  }
  const by = {};
  for (const p of plans.values()) {
    const s = (by[p.strategy] ||= { n: 0, total_r: 0, wins: 0 });
    s.n += 1;
    s.total_r += p.r;
    if (p.r > 0) s.wins += 1;
  }
  for (const s of Object.values(by)) {
    s.avg_r = s.n ? s.total_r / s.n : null;
    s.win_rate = s.n ? (100 * s.wins) / s.n : null;
  }
  return by;
}

export default async function handler(req, res) {
  if (req.method !== 'GET') return res.status(405).json({ detail: 'Método no permitido' });
  const sql = db();
  await ensureSchema(sql);
  const user = await resolveUser(req, sql);
  if (!user) return res.status(401).json({ detail: 'Inicia sesión para continuar' });

  const [status] = await sql`SELECT data, updated_at FROM bot_status WHERE id = 1`;
  const trades = await sql`SELECT * FROM trades ORDER BY COALESCE(close_time, open_time) DESC NULLS LAST LIMIT 300`;
  const events = await sql`SELECT ts, text FROM events ORDER BY ts DESC LIMIT 40`;
  const [forward] = await sql`SELECT data FROM forward_reports ORDER BY generated DESC LIMIT 1`;
  // Curva: una muestra por cada 30 minutos (la última del tramo) de los últimos 31 días, como mucho ~1 500 puntos
  const equity = await sql`SELECT DISTINCT ON (bucket) bucket AS t, balance, equity FROM (
      SELECT date_bin('30 minutes', ts, TIMESTAMPTZ '2026-01-01') AS bucket, ts, balance, equity
      FROM equity_samples WHERE ts > now() - interval '31 days') x
    ORDER BY bucket, ts DESC`;

  res.setHeader('Cache-Control', 'no-store');
  return res.status(200).json({
    user,
    status: status?.data ?? null,
    synced_at: status?.updated_at ?? null,
    trades: trades.slice(0, 60),
    stats: stats(trades),
    events,
    forward: forward?.data ?? null,
    equity,
  });
}
