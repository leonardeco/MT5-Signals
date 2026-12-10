import React, { useCallback, useEffect, useState } from 'react';
import { Activity, Bell, Bot, Clock, FlaskConical, Layers, Loader2, LineChart, Pause, Play, Radar, RefreshCw, ShieldCheck, Wallet } from 'lucide-react';
import { getViewToken } from '../api';
import type { CloudUser } from '../api';

// Vista «Bot» de la app publicada (fase 8): lee la copia en la nube (Neon vía /api/bot), así que funciona aunque
// el PC esté apagado, mostrando lo último que el motor sincronizó. Solo el administrador puede pausar o reanudar.

interface CloudPosition { symbol: string; type: string; volume: number; price_open: number; price_current?: number;
  sl: number; tp: number; profit: number; is_breakeven?: boolean }
interface CloudSignalSummary { symbol: string; direction: string; state?: string; score?: number }
interface CloudStrategy { name: string; stage: string; can_send: boolean; send_reason: string;
  live?: { n: number; avg_r: number | null }; expected_r?: number;
  symbols?: Record<string, { estado: string; periodo?: string | null; sesiones_para_rebalanceo?: number | null }> }
interface CloudStatus {
  ts: string; mt5_connected: boolean; autotrading: boolean; paused: boolean; guardian?: boolean | null;
  verdict?: string | null;
  account: { balance?: number; equity?: number; profit?: number };
  risk: { daily_pnl_pct?: number; max_daily_loss_pct?: number; locked?: boolean };
  cuenta: { login?: number; demo?: boolean; hedging?: boolean; algo_trading?: boolean };
  positions: CloudPosition[];
  signals?: CloudSignalSummary[];
  strategies: Record<string, CloudStrategy>;
}
interface CloudTrade { ticket: number; symbol: string; direction: string; strategy: string; leg?: string;
  status: string; profit?: number | null; r_multiple?: number | null; open_time?: string; close_time?: string | null }
interface StrategyStats { n: number; avg_r: number | null; win_rate: number | null; total_r: number }
interface EquityPoint { t: string; balance: number; equity: number }
interface BotResponse {
  equity?: EquityPoint[];
  status: CloudStatus | null; synced_at: string | null; trades: CloudTrade[];
  stats: Record<string, StrategyStats>; events: { ts: string; text: string }[];
  forward: { MOTOR?: { n: number; avg_r?: number; t_stat?: number }; 'H-B'?: { n: number; avg_r?: number; t_stat?: number } } | null;
}

const STAGE: Record<string, { label: string; color: string }> = {
  SOMBRA: { label: 'Sombra', color: '#94a3b8' },
  ENSAYO_DEMO: { label: 'Ensayo demo', color: '#38bdf8' },
  REAL_MICRO: { label: 'Real 0,25 %', color: '#f59e0b' },
  REAL: { label: 'Real 1 %', color: '#10b981' },
};
const ONLINE_MINUTES = 20;

const money = (n?: number | null) => (n == null ? '—' : n.toLocaleString('es-CO', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const fmtR = (r?: number | null) => (r == null ? '—' : `${r >= 0 ? '+' : ''}${r.toFixed(2)}R`);
const rColor = (r?: number | null) => ((r ?? 0) > 0 ? '#10b981' : (r ?? 0) < 0 ? '#ef4444' : 'var(--text-secondary)');
const when = (iso?: string | null) => (iso ? new Date(iso).toLocaleString('es-CO', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—');

function ago(iso?: string | null): { minutes: number; text: string } {
  if (!iso) return { minutes: Infinity, text: 'nunca' };
  const minutes = (Date.now() - new Date(iso).getTime()) / 60000;
  if (minutes < 1) return { minutes, text: 'hace menos de 1 min' };
  if (minutes < 60) return { minutes, text: `hace ${Math.round(minutes)} min` };
  if (minutes < 48 * 60) return { minutes, text: `hace ${Math.round(minutes / 60)} h` };
  return { minutes, text: `hace ${Math.round(minutes / 1440)} días` };
}

const RANGES = [
  { key: '1d', label: '24 h', hours: 24 },
  { key: '7d', label: '7 días', hours: 24 * 7 },
  { key: '30d', label: '30 días', hours: 24 * 30 },
] as const;

/** Puntos del periodo y su resultado. Sin datos de todo el periodo (el bot es nuevo) se usa lo que haya y se dice. */
function equityWindow(points: EquityPoint[], hours: number, now = Date.now()) {
  const from = now - hours * 3600_000;
  const inRange = points.filter((p) => new Date(p.t).getTime() >= from);
  if (inRange.length < 2) return { points: inRange, change: null as number | null, pct: null as number | null, partial: false };
  const first = inRange[0];
  const last = inRange[inRange.length - 1];
  const change = last.equity - first.equity;
  // «desde que hay datos»: el primer punto está claramente después del inicio del periodo
  const partial = new Date(first.t).getTime() - from > Math.max(3600_000, hours * 3600_000 * 0.1);
  return { points: inRange, change, pct: first.equity ? (100 * change) / first.equity : null, partial };
}

const EquityChart: React.FC<{ points: EquityPoint[]; color: string }> = ({ points, color }) => {
  const W = 320;
  const H = 130;
  const PAD = 6;
  const values = points.map((p) => p.equity);
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || Math.max(Math.abs(hi) * 0.0005, 1);
  const t0 = new Date(points[0].t).getTime();
  const t1 = new Date(points[points.length - 1].t).getTime();
  const x = (t: string) => PAD + ((new Date(t).getTime() - t0) / (t1 - t0 || 1)) * (W - 2 * PAD);
  const y = (v: number) => H - PAD - ((v - (lo - span * 0.1)) / (span * 1.2)) * (H - 2 * PAD);
  const line = points.map((p) => `${x(p.t).toFixed(1)},${y(p.equity).toFixed(1)}`).join(' ');
  const area = `${line} ${x(points[points.length - 1].t).toFixed(1)},${H - PAD} ${x(points[0].t).toFixed(1)},${H - PAD}`;
  const base = y(points[0].equity);
  const last = points[points.length - 1];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="bot-chart" role="img" aria-label="Curva de equidad">
      <line x1={PAD} x2={W - PAD} y1={base} y2={base} stroke="rgba(148,163,184,0.45)" strokeDasharray="4 4" />
      <polygon points={area} fill={color} opacity="0.14" />
      <polyline points={line} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(last.t)} cy={y(last.equity)} r="3.5" fill={color} />
    </svg>
  );
};

const EquityCard: React.FC<{ points: EquityPoint[] }> = ({ points }) => {
  const [range, setRange] = useState<(typeof RANGES)[number]['key']>('7d');
  const cfg = RANGES.find((r) => r.key === range)!;
  const win = equityWindow(points, cfg.hours);
  const color = (win.change ?? 0) < 0 ? '#ef4444' : '#10b981';
  return (
    <Card title="Cómo va la cuenta" icon={<LineChart size={17} color="#38bdf8" />}>
      <div className="bot-tabs bot-range" role="tablist">
        {RANGES.map((r) => (
          <button key={r.key} className={r.key === range ? 'active' : ''} onClick={() => setRange(r.key)}>{r.label}</button>
        ))}
      </div>
      {win.change == null ? (
        <div className="bot-muted">Aún no hay suficientes datos de la cuenta para dibujar la curva: el bot guarda un punto cada 5 minutos y los sube cada 15.</div>
      ) : (
        <>
          <div className="bot-row" style={{ alignItems: 'baseline' }}>
            <b style={{ fontSize: '1.5rem', color }}>{win.change >= 0 ? '+' : ''}{money(win.change)}</b>
            <b style={{ color }}>{win.pct != null ? `${win.pct >= 0 ? '+' : ''}${win.pct.toFixed(2)} %` : ''}</b>
          </div>
          <div className="bot-muted">
            {win.change === 0 ? 'Sin cambios: ' : win.change > 0 ? 'Ganando: ' : 'Perdiendo: '}
            equidad de {money(win.points[0].equity)} a {money(win.points[win.points.length - 1].equity)}
            {win.partial && <> · solo desde {when(win.points[0].t)} (el bot es nuevo)</>}
          </div>
          <EquityChart points={win.points} color={color} />
          <div className="bot-muted">La línea punteada es el punto de partida del periodo. Es una cuenta demo: el resultado no es dinero real.</div>
        </>
      )}
    </Card>
  );
};

const Card: React.FC<{ title: string; icon: React.ReactNode; children: React.ReactNode }> = ({ title, icon, children }) => (
  <section className="glass-panel bot-card">
    <h2 className="bot-card-title">{icon}{title}</h2>
    {children}
  </section>
);

function colombiaSessionOpen(now = new Date()): boolean {
  // Colombia es UTC-5 todo el año (sin horario de verano): L-V de 02:00 a 16:00
  const utcMs = now.getTime() + now.getTimezoneOffset() * 60_000;
  const col = new Date(utcMs - 5 * 3600_000);
  const day = col.getDay();
  const hour = col.getHours();
  return day >= 1 && day <= 5 && hour >= 2 && hour < 16;
}

const SIGNAL_STATE_COLOR: Record<string, string> = {
  ACTIVADA: '#10b981',
  EN_ZONA: '#f59e0b',
  PREPARANDO: '#38bdf8',
  DESCARTADA: '#a855f7',
  INVALIDADA: '#ef4444',
  EXPIRADA: '#64748b',
  SIN_SETUP: '#64748b',
};

export const BotCloudView: React.FC<{
  user: CloudUser;
  onMessage: (msg: string) => void;
  onUnauthorized: () => void;
}> = ({ user, onMessage, onUnauthorized }) => {
  const isAdmin = user.role === 'admin';
  const [data, setData] = useState<BotResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [pending, setPending] = useState<string | null>(null);

  const load = useCallback(async () => {
    const token = getViewToken();
    if (!token) {
      onUnauthorized();
      return;
    }
    setLoading(true);
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const requests: [Promise<Response>, Promise<Response | null>] = [
        fetch('/api/bot', { cache: 'no-store', headers }),
        isAdmin ? fetch('/api/command', { cache: 'no-store', headers }) : Promise.resolve(null),
      ];
      const [botRes, cmdRes] = await Promise.all(requests);
      if (botRes.status === 401) {
        onUnauthorized();
        return;
      }
      if (!botRes.ok) throw new Error(`HTTP ${botRes.status}`);
      setData(await botRes.json());
      const cmd = cmdRes && cmdRes.ok ? await cmdRes.json() : null;
      setPending(cmd?.pending?.action ?? null);
      setError(null);
    } catch (err: any) {
      setError(`No se pudo leer la nube: ${err.message}`);
    } finally {
      setLoading(false);
    }
  }, [isAdmin, onUnauthorized]);

  useEffect(() => {
    const first = setTimeout(load, 0);
    const id = setInterval(load, 30_000);
    return () => { clearTimeout(first); clearInterval(id); };
  }, [load]);

  const sendCommand = async (action: 'pausar' | 'reanudar') => {
    if (!isAdmin) return;
    const verb = action === 'pausar' ? 'pausar las entradas nuevas' : 'quitar la pausa';
    if (!window.confirm(`¿${verb[0].toUpperCase()}${verb.slice(1)}? Las posiciones abiertas no se tocan.`)) return;
    try {
      const res = await fetch('/api/command', {
        method: 'POST',
        headers: { Authorization: `Bearer ${getViewToken()}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ action }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail ?? res.status);
      setPending(action);
      onMessage(`Orden enviada: ${action}. ${body.detail ?? ''}`);
    } catch (err: any) {
      onMessage(`No se envió la orden: ${err.message}`);
    }
  };

  const st = data?.status;
  const sync = ago(st?.ts ?? data?.synced_at);
  const online = sync.minutes < ONLINE_MINUTES;
  const sessionNow = colombiaSessionOpen();
  const demoOperating = Boolean(st?.autotrading && !st?.paused && !st?.risk?.locked && st?.mt5_connected);

  return (
    <div className="bot-view">
      {error && <div className="notice notice-warn">{error}</div>}
      {!data && <div className="notice notice-info"><Loader2 size={16} className="animate-spin" /> Cargando el bot…</div>}

      {st && (
        <Card title="Estado Operativo Demo" icon={<Activity size={17} color="#38bdf8" />}>
          <div className="bot-row" style={{ justifyContent: 'space-between' }}>
            <div className="bot-row">
              <span className="chip" style={{ color: online ? '#10b981' : '#f59e0b', borderColor: online ? '#10b981' : '#f59e0b' }}>
                {online ? '● Motor en línea' : '○ Motor sin conexión'}
              </span>
              <span
                className="chip"
                style={{
                  color: demoOperating ? '#10b981' : '#f59e0b',
                  borderColor: demoOperating ? 'rgba(16,185,129,0.45)' : 'rgba(245,158,11,0.45)',
                }}
              >
                {demoOperating ? '🤖 Operando Solo en Demo' : st.paused ? '⏸ En pausa' : '⏸ Espera'}
              </span>
            </div>
            <span className="bot-muted">sincronizado {sync.text}</span>
          </div>
          <div className="bot-kpis">
            <div><span>Balance Demo</span><b>{money(st.account.balance)}</b></div>
            <div><span>Equidad</span><b>{money(st.account.equity)}</b></div>
            <div><span>Día</span><b style={{ color: rColor(st.risk.daily_pnl_pct) }}>{(st.risk.daily_pnl_pct ?? 0).toFixed(2)} %</b></div>
            <div><span>Abiertas</span><b>{st.positions.length}</b></div>
          </div>
          <div className="bot-row bot-chips">
            <span className="chip" style={{ color: sessionNow ? '#10b981' : '#94a3b8', borderColor: sessionNow ? 'rgba(16,185,129,0.4)' : undefined }}>
              <Clock size={11} /> {sessionNow ? 'Sesión abierta (02:00–16:00 COL)' : 'Fuera de horario intradía (L–V 02:00–16:00 COL)'}
            </span>
            {st.risk.locked && <span className="chip" style={{ color: '#ef4444' }}>🚨 Kill switch (-3 %)</span>}
            <span className="chip">{st.mt5_connected ? 'MT5 conectado' : 'MT5 desconectado'}</span>
            <span className="chip"><ShieldCheck size={12} /> EA Guardián {st.guardian ? 'activo' : 'inactivo'}</span>
            <span className="chip">Cuenta {st.cuenta.login} · {st.cuenta.demo ? 'DEMO' : 'REAL'}</span>
          </div>
          {st.verdict && <div className="bot-muted" style={{ marginTop: 4 }}>🧭 {st.verdict}</div>}
          <div className="bot-row" style={{ marginTop: 8 }}>
            {isAdmin ? (
              st.paused || pending === 'pausar' ? (
                <button className="btn-ghost bot-big" onClick={() => sendCommand('reanudar')} disabled={pending === 'reanudar'}>
                  <Play size={15} /> {pending === 'reanudar' ? 'Reanudar enviado…' : 'Quitar la pausa'}
                </button>
              ) : (
                <button className="btn-ghost bot-big" onClick={() => sendCommand('pausar')} disabled={pending === 'pausar'}>
                  <Pause size={15} /> {pending === 'pausar' ? 'Pausa enviada…' : 'Pausar entradas nuevas'}
                </button>
              )
            ) : (
              <span className="bot-muted" style={{ flex: 1 }}>
                👁️ Vista en vivo de la cuenta Demo (el bot opera automáticamente en horario de mercado).
              </span>
            )}
            <button className="btn-ghost" onClick={load} disabled={loading} aria-label="Actualizar">
              <RefreshCw size={14} className={loading ? 'animate-spin' : undefined} />
            </button>
          </div>
          {isAdmin && pending && <div className="bot-muted">Orden pendiente: {pending}. El PC la aplica en menos de un minuto si está encendido.</div>}
        </Card>
      )}

      {data && <EquityCard points={data.equity ?? []} />}

      {st && st.signals && st.signals.length > 0 && (
        <Card title="Radar de Mercado en Vivo (5 Activos)" icon={<Radar size={17} color="#38bdf8" />}>
          <div className="bot-muted">
            El Motor Intradía (M15/M5) escanea cada 1,5 s y ejecuta automáticamente cuando el estado pasa a <b>ACTIVADA</b> dentro del horario L–V 02:00 a 16:00 COL.
          </div>
          <div>
            {st.signals.map((sig) => {
              const stLabel = sig.state || 'SIN_SETUP';
              const stColor = SIGNAL_STATE_COLOR[stLabel] || '#64748b';
              const dirColor = sig.direction === 'BUY' ? '#10b981' : sig.direction === 'SELL' ? '#ef4444' : '#94a3b8';
              return (
                <div key={sig.symbol} className="bot-item bot-row" style={{ justifyContent: 'space-between' }}>
                  <div className="bot-row">
                    <b className="num-mono">{sig.symbol}</b>
                    <span className="chip" style={{ color: dirColor, borderColor: `${dirColor}55` }}>
                      {sig.direction}
                    </span>
                  </div>
                  <div className="bot-row">
                    <span className="chip" style={{ color: stColor, borderColor: `${stColor}55` }}>
                      {stLabel.replace('_', ' ')}
                    </span>
                    <span className="num-mono bot-muted" style={{ minWidth: 44, textAlign: 'right' }}>
                      {sig.score ?? 0}/100
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {st && Object.keys(st.strategies).length > 0 && (
        <Card title="Estrategias Operando en Demo" icon={<Layers size={17} color="#38bdf8" />}>
          {Object.entries(st.strategies).map(([key, s]) => {
            const stage = STAGE[s.stage] ?? { label: s.stage, color: '#94a3b8' };
            const stats = data?.stats?.[key];
            const scheduleNote = key === 'MOTOR'
              ? 'Horario: L–V 02:00 a 16:00 COL · Riesgo 1 % · Parcial TP1 + BE + salida 8 h'
              : 'Horario: Rebalanceo cada 21 sesiones D1 (01:00–22:00 servidor) · Riesgo 1 % · Stop 3R';
            return (
              <div key={key} className="bot-item">
                <div className="bot-row" style={{ justifyContent: 'space-between' }}>
                  <strong>{s.name}</strong>
                  <span className="chip" style={{ color: s.can_send ? '#10b981' : stage.color, borderColor: s.can_send ? '#10b981' : stage.color }}>
                    {s.can_send ? `● ${stage.label} · Activa` : stage.label}
                  </span>
                </div>
                <div className="bot-muted" style={{ marginTop: 2 }}>{scheduleNote}</div>
                <div className="bot-muted">
                  {s.can_send ? 'Operativa en Demo' : `No opera: ${s.send_reason}`} · cerradas {stats?.n ?? 0} ·
                  media <b style={{ color: rColor(stats?.avg_r) }}>{fmtR(stats?.avg_r)}</b> (esperado {fmtR(s.expected_r)})
                  {stats?.win_rate != null && <> · aciertos {stats.win_rate.toFixed(0)} %</>}
                </div>
                {s.symbols && (
                  <div className="bot-symbols">
                    {Object.entries(s.symbols).map(([sym, v]) => (
                      <div key={sym}><span className="num-mono">{sym}</span> {v.estado}
                        {v.sesiones_para_rebalanceo != null && <span className="bot-muted"> · rebalanceo en {v.sesiones_para_rebalanceo} sesiones</span>}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </Card>
      )}

      {st && st.positions.length > 0 && (
        <Card title="Posiciones abiertas" icon={<Wallet size={17} color="#38bdf8" />}>
          {st.positions.map((p, i) => (
            <div key={i} className="bot-item bot-row" style={{ justifyContent: 'space-between' }}>
              <span><b>{p.symbol}</b> {p.type} {p.volume} L @ {p.price_open}{p.is_breakeven ? ' · BE' : ''}</span>
              <b style={{ color: rColor(p.profit) }}>{money(p.profit)}</b>
            </div>
          ))}
        </Card>
      )}

      {data && (
        <Card title="Últimas operaciones" icon={<Bot size={17} color="#38bdf8" />}>
          {data.trades.length === 0 && <div className="bot-muted">Aún no hay operaciones del bot.</div>}
          {data.trades.slice(0, 20).map((t) => (
            <div key={t.ticket} className="bot-item bot-row" style={{ justifyContent: 'space-between' }}>
              <span>
                <b>{t.symbol}</b> {t.direction} <span className="bot-muted">{t.strategy}{t.leg ? ` · ${t.leg}` : ''} · {when(t.close_time ?? t.open_time)}</span>
              </span>
              <span style={{ textAlign: 'right' }}>
                {t.status === 'OPEN' ? <span className="chip">abierta</span> : (
                  <><b style={{ color: rColor(t.r_multiple) }}>{fmtR(t.r_multiple)}</b> <span className="bot-muted">{money(t.profit)}</span></>
                )}
              </span>
            </div>
          ))}
        </Card>
      )}

      {data?.forward && (
        <Card title="Prueba a futuro (reglas congeladas)" icon={<FlaskConical size={17} color="#38bdf8" />}>
          {(['MOTOR', 'H-B'] as const).map((k) => {
            const r = data.forward?.[k];
            return r ? (
              <div key={k} className="bot-item bot-row" style={{ justifyContent: 'space-between' }}>
                <b>{k}</b>
                <span>n={r.n} · <b style={{ color: rColor(r.avg_r) }}>{fmtR(r.avg_r)}</b>{r.t_stat != null ? ` · t ${r.t_stat.toFixed(2)}` : ''}</span>
              </div>
            ) : null;
          })}
          <div className="bot-muted">Hay ventaja demostrada solo con t ≥ 2 y muestra suficiente; te llega un aviso cuando toque decidir.</div>
        </Card>
      )}

      {data && data.events.length > 0 && (
        <Card title="Avisos recientes" icon={<Bell size={17} color="#38bdf8" />}>
          {data.events.slice(0, 15).map((e, i) => (
            <div key={i} className="bot-item">
              <div className="bot-muted">{when(e.ts)}</div>
              <div style={{ whiteSpace: 'pre-line', wordBreak: 'break-word' }}>{e.text}</div>
            </div>
          ))}
        </Card>
      )}
    </div>
  );
};
