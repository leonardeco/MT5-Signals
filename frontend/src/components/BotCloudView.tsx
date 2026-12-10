import React, { useCallback, useEffect, useState } from 'react';
import { Activity, Bell, Bot, FlaskConical, Layers, Loader2, Pause, Play, RefreshCw, ShieldCheck, Wallet } from 'lucide-react';
import { getViewToken, setViewToken } from '../api';

// Vista «Bot» de la app publicada (fase 8): lee la copia en la nube (Neon vía /api/bot), así que funciona aunque
// el PC esté apagado, mostrando lo último que el motor sincronizó. Desde aquí solo se puede pausar o reanudar.

interface CloudPosition { symbol: string; type: string; volume: number; price_open: number; price_current?: number;
  sl: number; tp: number; profit: number; is_breakeven?: boolean }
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
  strategies: Record<string, CloudStrategy>;
}
interface CloudTrade { ticket: number; symbol: string; direction: string; strategy: string; leg?: string;
  status: string; profit?: number | null; r_multiple?: number | null; open_time?: string; close_time?: string | null }
interface StrategyStats { n: number; avg_r: number | null; win_rate: number | null; total_r: number }
interface BotResponse {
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

const Card: React.FC<{ title: string; icon: React.ReactNode; children: React.ReactNode }> = ({ title, icon, children }) => (
  <section className="glass-panel bot-card">
    <h2 className="bot-card-title">{icon}{title}</h2>
    {children}
  </section>
);

export const BotCloudView: React.FC<{ onMessage: (msg: string) => void }> = ({ onMessage }) => {
  const [token, setToken] = useState(getViewToken());
  const [draft, setDraft] = useState('');
  const [data, setData] = useState<BotResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [pending, setPending] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const [botRes, cmdRes] = await Promise.all([
        fetch('/api/bot', { cache: 'no-store', headers }),
        fetch('/api/command', { cache: 'no-store', headers }),
      ]);
      if (botRes.status === 401) {
        setViewToken('');
        setToken('');
        setError('Clave incorrecta');
        return;
      }
      if (!botRes.ok) throw new Error(`HTTP ${botRes.status}`);
      setData(await botRes.json());
      const cmd = cmdRes.ok ? await cmdRes.json() : null;
      setPending(cmd?.pending?.action ?? null);
      setError(null);
    } catch (err: any) {
      setError(`No se pudo leer la nube: ${err.message}`);
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    if (!token) return;
    const first = setTimeout(load, 0);
    const id = setInterval(load, 30_000);
    return () => { clearTimeout(first); clearInterval(id); };
  }, [token, load]);

  const sendCommand = async (action: 'pausar' | 'reanudar') => {
    const verb = action === 'pausar' ? 'pausar las entradas nuevas' : 'quitar la pausa';
    if (!window.confirm(`¿${verb[0].toUpperCase()}${verb.slice(1)}? Las posiciones abiertas no se tocan.`)) return;
    try {
      const res = await fetch('/api/command', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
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

  if (!token) {
    return (
      <form className="notice notice-info" onSubmit={(e) => { e.preventDefault(); setViewToken(draft); setToken(draft.trim()); }}>
        <Bot size={18} color="#38bdf8" style={{ flexShrink: 0 }} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <strong>Escribe la clave del celular.</strong>
          <div>Está en el panel local de tu PC (engranaje). Con ella ves el bot y puedes pausarlo; no se opera desde aquí.</div>
          {error && <div style={{ color: '#fca5a5', marginTop: 4 }}>{error}</div>}
          <input className="bot-input" value={draft} onChange={(e) => setDraft(e.target.value)} autoComplete="off" spellCheck={false} />
        </div>
        <div className="notice-actions"><button className="btn-ghost" type="submit">Entrar</button></div>
      </form>
    );
  }

  const st = data?.status;
  const sync = ago(st?.ts ?? data?.synced_at);
  const online = sync.minutes < ONLINE_MINUTES;

  return (
    <div className="bot-view">
      {error && <div className="notice notice-warn">{error}</div>}
      {!data && <div className="notice notice-info"><Loader2 size={16} className="animate-spin" /> Cargando el bot…</div>}

      {st && (
        <Card title="Estado" icon={<Activity size={17} color="#38bdf8" />}>
          <div className="bot-row">
            <span className="chip" style={{ color: online ? '#10b981' : '#f59e0b', borderColor: online ? '#10b981' : '#f59e0b' }}>
              {online ? '● PC en línea' : '○ PC sin conexión'}
            </span>
            <span className="bot-muted">última sincronización {sync.text}</span>
          </div>
          <div className="bot-kpis">
            <div><span>Balance</span><b>{money(st.account.balance)}</b></div>
            <div><span>Equidad</span><b>{money(st.account.equity)}</b></div>
            <div><span>Día</span><b style={{ color: rColor(st.risk.daily_pnl_pct) }}>{(st.risk.daily_pnl_pct ?? 0).toFixed(2)} %</b></div>
            <div><span>Abiertas</span><b>{st.positions.length}</b></div>
          </div>
          <div className="bot-row bot-chips">
            <span className="chip">{st.autotrading ? '🤖 Auto-trading encendido' : '⏸ Auto-trading apagado'}</span>
            {st.paused && <span className="chip" style={{ color: '#f59e0b' }}>⏸ En pausa</span>}
            {st.risk.locked && <span className="chip" style={{ color: '#ef4444' }}>🚨 Kill switch</span>}
            <span className="chip">{st.mt5_connected ? 'MT5 conectado' : 'MT5 desconectado'}</span>
            <span className="chip"><ShieldCheck size={12} /> Guardián {st.guardian ? 'activo' : 'inactivo'}</span>
            <span className="chip">Cuenta {st.cuenta.login} · {st.cuenta.demo ? 'DEMO' : 'REAL'}</span>
          </div>
          {st.verdict && <div className="bot-muted" style={{ marginTop: 6 }}>🧭 {st.verdict}</div>}
          <div className="bot-row" style={{ marginTop: 10 }}>
            {st.paused || pending === 'pausar' ? (
              <button className="btn-ghost bot-big" onClick={() => sendCommand('reanudar')} disabled={pending === 'reanudar'}>
                <Play size={15} /> {pending === 'reanudar' ? 'Reanudar enviado…' : 'Quitar la pausa'}
              </button>
            ) : (
              <button className="btn-ghost bot-big" onClick={() => sendCommand('pausar')} disabled={pending === 'pausar'}>
                <Pause size={15} /> {pending === 'pausar' ? 'Pausa enviada…' : 'Pausar entradas nuevas'}
              </button>
            )}
            <button className="btn-ghost" onClick={load} disabled={loading} aria-label="Actualizar">
              <RefreshCw size={14} className={loading ? 'animate-spin' : undefined} />
            </button>
          </div>
          {pending && <div className="bot-muted">Orden pendiente: {pending}. El PC la aplica en menos de un minuto si está encendido.</div>}
        </Card>
      )}

      {st && Object.keys(st.strategies).length > 0 && (
        <Card title="Estrategias" icon={<Layers size={17} color="#38bdf8" />}>
          {Object.entries(st.strategies).map(([key, s]) => {
            const stage = STAGE[s.stage] ?? { label: s.stage, color: '#94a3b8' };
            const stats = data?.stats?.[key];
            return (
              <div key={key} className="bot-item">
                <div className="bot-row" style={{ justifyContent: 'space-between' }}>
                  <strong>{s.name}</strong>
                  <span className="chip" style={{ color: stage.color, borderColor: stage.color }}>{stage.label}</span>
                </div>
                <div className="bot-muted">
                  {s.can_send ? 'Puede operar' : `No opera: ${s.send_reason}`} · cerradas {stats?.n ?? 0} ·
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
