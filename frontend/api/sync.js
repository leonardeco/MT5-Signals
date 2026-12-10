// POST /api/sync — el motor envía su historial (solo con MT5_SYNC_TOKEN). Escribe en Neon con «upsert».
// Se llama solo cuando algo cambia y cada 15 min como pulso, para que Neon pueda dormirse (plan gratis).
import { db, ensureSchema, isMotor, readJson } from './_lib.js';

const MAX_BYTES = 1_000_000;

export default async function handler(req, res) {
  if (req.method !== 'POST') return res.status(405).json({ detail: 'Método no permitido' });
  if (!isMotor(req)) return res.status(401).json({ detail: 'Clave del motor incorrecta' });

  let body;
  try {
    body = readJson(req);
  } catch {
    return res.status(400).json({ detail: 'JSON inválido' });
  }
  if (JSON.stringify(body).length > MAX_BYTES) return res.status(413).json({ detail: 'Demasiado grande' });

  const sql = db();
  await ensureSchema(sql);

  if (body.status) {
    await sql`INSERT INTO bot_status (id, data, updated_at) VALUES (1, ${JSON.stringify(body.status)}::jsonb, now())
              ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()`;
  }

  const trades = Array.isArray(body.trades) ? body.trades.slice(0, 500) : [];
  for (const t of trades) {
    await sql`INSERT INTO trades (ticket, symbol, direction, strategy, leg, group_id, volume, entry_price,
                close_price, sl, tp, status, profit, r_multiple, open_time, close_time, updated_at)
              VALUES (${t.ticket}, ${t.symbol}, ${t.direction}, ${t.strategy}, ${t.leg}, ${t.group_id}, ${t.volume},
                ${t.entry_price}, ${t.close_price}, ${t.sl}, ${t.tp}, ${t.status}, ${t.profit}, ${t.r_multiple},
                ${t.open_time}, ${t.close_time}, now())
              ON CONFLICT (ticket) DO UPDATE SET status = EXCLUDED.status, close_price = EXCLUDED.close_price,
                profit = EXCLUDED.profit, r_multiple = EXCLUDED.r_multiple, close_time = EXCLUDED.close_time,
                strategy = EXCLUDED.strategy, updated_at = now()`;
  }

  const events = Array.isArray(body.events) ? body.events.slice(0, 200) : [];
  for (const e of events) {
    await sql`INSERT INTO events (ts, text) VALUES (${e.ts}, ${String(e.text).slice(0, 2000)})
              ON CONFLICT (ts, text) DO NOTHING`;
  }

  // Curva de equidad: una sola consulta por envío (el motor reenvía las últimas 36 h; lo repetido se ignora)
  const equity = (Array.isArray(body.equity) ? body.equity : []).slice(0, 600)
    .filter((e) => e && e.ts && Number.isFinite(e.balance) && Number.isFinite(e.equity));
  if (equity.length) {
    await sql`INSERT INTO equity_samples (ts, balance, equity)
              SELECT x.ts, x.balance, x.equity FROM jsonb_to_recordset(${JSON.stringify(equity)}::jsonb)
                AS x(ts timestamptz, balance double precision, equity double precision)
              ON CONFLICT (ts) DO NOTHING`;
    await sql`DELETE FROM equity_samples WHERE ts < now() - interval '90 days'`;
  }

  if (body.forward?.generado) {
    await sql`INSERT INTO forward_reports (generated, data) VALUES (${body.forward.generado}, ${JSON.stringify(body.forward)}::jsonb)
              ON CONFLICT (generated) DO NOTHING`;
  }

  return res.status(200).json({ ok: true, trades: trades.length, events: events.length, equity: equity.length });
}
