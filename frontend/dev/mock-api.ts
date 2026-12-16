// API de ejemplo SOLO para diseñar y revisar la interfaz con `npm run dev` (apply: 'serve'): nunca entra en el build.
// Las funciones reales viven en frontend/api (Vercel). Los datos son inventados: ninguna cuenta ni clave reales.
//
// Se usa abriendo http://app.localhost:5180 (cualquier host que no sea localhost activa la versión publicada) y
// guardando una clave cualquiera en localStorage: localStorage['mt5quant.viewToken'] = 'demo'.
// Variantes: ?mock=offline (PC sin conexión), ?mock=pausa, ?mock=kill, ?mock=viewer, ?mock=vacio.
import type { IncomingMessage, ServerResponse } from 'node:http';
import type { Plugin } from 'vite';

const HOUR = 3600_000;

function rng(seed: number) {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) % 4294967296;
    return s / 4294967296;
  };
}

function equitySeries(now: number, empty: boolean) {
  if (empty) return [];
  const rand = rng(7);
  const out: { t: string; balance: number; equity: number }[] = [];
  let eq = 99_820;
  const start = now - 5 * 24 * HOUR;
  for (let t = start; t <= now; t += 0.5 * HOUR) {
    eq += (rand() - 0.46) * 30;
    if (t > now - 2 * 24 * HOUR && t < now - 2 * 24 * HOUR + 3 * HOUR) eq += 210;   // un cierre ganador
    out.push({ t: new Date(t).toISOString(), balance: 100_037.96, equity: Math.round(eq * 100) / 100 });
  }
  return out;
}

function botPayload(now: number, mode: string) {
  const offline = mode === 'offline';
  const syncedAt = new Date(now - (offline ? 3.4 * HOUR : 2 * 60_000)).toISOString();
  const locked = mode === 'kill';
  const strategies = {
    MOTOR: {
      name: 'Motor intradía (M15/M5)', stage: 'ENSAYO_DEMO', can_send: true, send_reason: 'cuenta demo',
      live: { n: 3, avg_r: 0.058 }, expected_r: -0.04,
    },
    'H-B': {
      name: 'H-B · tendencia 12 meses (D1)', stage: 'ENSAYO_DEMO', can_send: true, send_reason: 'cuenta demo',
      live: { n: 0, avg_r: null }, expected_r: 0.067,
      symbols: {
        US100: { estado: 'sin posición', periodo: 'H-B 2026-11-20', sesiones_para_rebalanceo: 4 },
        EURUSD: { estado: 'sin posición', periodo: 'H-B 2026-11-27', sesiones_para_rebalanceo: 9 },
        GBPUSD: { estado: 'sin posición', periodo: 'H-B 2026-11-30', sesiones_para_rebalanceo: 10 },
        USDJPY: { estado: 'sin posición', periodo: 'H-B 2026-11-27', sesiones_para_rebalanceo: 9 },
        XAUUSD: { estado: 'sin posición', periodo: 'H-B 2026-12-03', sesiones_para_rebalanceo: 13 },
      },
    },
  };
  const ago = (h: number) => new Date(now - h * HOUR).toISOString();
  const trades = [
    { ticket: 11883518138, symbol: 'USDJPY', direction: 'BUY', strategy: 'MOTOR', leg: 'TP2', group_id: 11883518080, status: 'CLOSED', profit: 251.73, r_multiple: 0.56, volume: 1.1, open_time: ago(23), close_time: ago(22.6) },
    { ticket: 11883518080, symbol: 'USDJPY', direction: 'BUY', strategy: 'MOTOR', leg: 'TP1', group_id: 11883518080, status: 'CLOSED', profit: 251.73, r_multiple: 0.56, volume: 1.1, open_time: ago(23), close_time: ago(22.6) },
    { ticket: 11883151111, symbol: 'XAUUSD', direction: 'SELL', strategy: 'MOTOR', leg: 'TP2', group_id: 11883151078, status: 'CLOSED', profit: -488.45, r_multiple: -1.0, volume: 0.2, open_time: ago(26), close_time: ago(23.4) },
    { ticket: 11883151078, symbol: 'XAUUSD', direction: 'SELL', strategy: 'MOTOR', leg: 'TP1', group_id: 11883151078, status: 'CLOSED', profit: -487.49, r_multiple: -1.0, volume: 0.2, open_time: ago(26), close_time: ago(23.4) },
    { ticket: 11881012355, symbol: 'USDJPY', direction: 'BUY', strategy: 'MOTOR', leg: 'TP2', group_id: 11881012328, status: 'CLOSED', profit: 0, r_multiple: 0, volume: 1.0, open_time: ago(30), close_time: ago(27) },
    { ticket: 11881012328, symbol: 'USDJPY', direction: 'BUY', strategy: 'MOTOR', leg: 'TP1', group_id: 11881012328, status: 'CLOSED', profit: 510.44, r_multiple: 1.07, volume: 1.0, open_time: ago(30), close_time: ago(28.4) },
  ];
  const e = (h: number, text: string) => ({ ts: ago(h), text });
  return {
    status: {
      ts: syncedAt, mt5_connected: !offline, autotrading: mode !== 'pausa-off', paused: mode === 'pausa', guardian: true,
      verdict: 'Fuera de sesión: el motor intradía vuelve a las 02:00',
      account: { balance: 100_037.96, equity: 100_037.96, profit: 0, free_margin: 100_037.96 },
      risk: { daily_pnl_pct: locked ? -3.04 : 0.0, max_daily_loss_pct: 3.0, locked, lock_reason: locked ? 'Pérdida diaria −3,04 %' : '' },
      cuenta: { login: 116947655, demo: true, hedging: true, algo_trading: true },
      positions: mode === 'vacio' ? [] : [
        { symbol: 'EURUSD', type: 'BUY', volume: 0.8, price_open: 1.07412, price_current: 1.07604, sl: 1.0712, tp: 1.0801, profit: 153.6, is_breakeven: false },
      ],
      signals: [
        { symbol: 'XAUUSD', direction: 'SELL', state: 'DESCARTADA', score: 70 },
        { symbol: 'EURUSD', direction: 'NEUTRAL', state: 'SIN_SETUP', score: 50 },
        { symbol: 'GBPUSD', direction: 'SELL', state: 'DESCARTADA', score: 70 },
        { symbol: 'US100', direction: 'NEUTRAL', state: 'SIN_SETUP', score: 25 },
        { symbol: 'USDJPY', direction: 'NEUTRAL', state: 'SIN_SETUP', score: 50 },
      ],
      strategies,
    },
    synced_at: syncedAt,
    trades: mode === 'vacio' ? [] : trades,
    stats: mode === 'vacio' ? {} : { MOTOR: { n: 3, avg_r: 0.058, win_rate: 66.7, total_r: 0.17 } },
    events: mode === 'vacio' ? [] : [
      e(22.6, '🏁 Orden USDJPY cerrada en ganancia: +503,46 USD'),
      e(23.4, '⛔ XAUUSD cerrada en stop: −975,94 USD'),
      e(26, '🚀 Orden SELL XAUUSD (QuantBot 80): TP1 0.1 L @ 3702.4 · TP2 0.1 L @ 3702.4\nSin ventaja demostrada: solo lectura'),
      e(30, '🚀 Orden BUY USDJPY (QuantBot 85): TP1 0.5 L @ 158.31 · TP2 0.5 L @ 158.31'),
    ],
    forward: { MOTOR: { n: 34, avg_r: 0.282, t_stat: 1.28 }, 'H-B': { n: 5, avg_r: -0.217, t_stat: -0.32 } },
    equity: equitySeries(now, mode === 'vacio'),
  };
}

function marketPayload(now: number) {
  const bot = botPayload(now, 'normal');
  return {
    type: 'MARKET_UPDATE', mt5_connected: true, published_at: now / 1000,
    account: bot.status.account, risk: { ...bot.status.risk, starting_balance: 100_000, current_equity: 100_037.96, current_balance: 100_037.96, daily_pnl: 0 },
    autotrading: true, paused: false, bot_logs: [], bot_mode: 'PARIDAD', positions: bot.status.positions, signals: [],
    strategies: bot.status.strategies, verdict: { status: 'ESPERAR', headline: 'Sin entrada ahora', detail: 'Fuera de horario del motor intradía.' },
  };
}

const USERS = [
  { id: 1, email: 'dueno@example.com', name: 'Dueño', has_password: true, role: 'admin', active: true, created_at: '2026-12-10T15:00:00Z', last_login_at: '2026-12-15T22:00:00Z' },
  { id: 2, email: 'familia@example.com', name: 'Familiar', has_password: true, role: 'viewer', active: true, created_at: '2026-12-11T15:00:00Z', last_login_at: null },
];

function send(res: ServerResponse, status: number, body?: unknown) {
  res.statusCode = status;
  if (body === undefined) return res.end();
  res.setHeader('Content-Type', 'application/json');
  res.setHeader('Cache-Control', 'no-store');
  res.end(JSON.stringify(body));
}

export function mockApi(): Plugin {
  return {
    name: 'mt5-mock-api',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use('/api', (req: IncomingMessage, res: ServerResponse, next) => {
        const url = new URL(req.url || '/', 'http://x');
        const mode = (req.headers.referer ? new URL(req.headers.referer).searchParams.get('mock') : null) || 'normal';
        const now = Date.now();
        const path = url.pathname.replace(/^\//, '').replace(/^api\//, '');
        if (path === 'auth') {
          if (req.method === 'POST') return send(res, 200, { ok: true });
          return send(res, 200, { user: { id: 1, email: mode === 'viewer' ? 'familia@example.com' : 'dueno@example.com', name: 'Demo', role: mode === 'viewer' ? 'viewer' : 'admin' }, admin_email: 'dueno@example.com' });
        }
        if (path === 'bot') return send(res, 200, botPayload(now, mode));
        if (path === 'view') return send(res, 200, marketPayload(now));
        if (path === 'command') return req.method === 'GET' ? send(res, 200, { pending: null }) : send(res, 202, { detail: 'El PC la aplicará en menos de un minuto' });
        if (path === 'users') return send(res, 200, { users: USERS, registration_mode: 'open', admin_email: 'dueno@example.com' });
        return next();
      });
    },
  };
}
