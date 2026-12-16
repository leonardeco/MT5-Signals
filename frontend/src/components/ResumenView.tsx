import React, { useMemo, useState } from 'react';
import { ChevronDown, Pause, Play, RefreshCw } from 'lucide-react';
import type { CloudUser } from '../api';
import type { CloudBot, CloudStatus, CloudTrade, EquityPoint } from '../cloud/useCloudBot';
import {
  STAGE_CHIP, STAGE_LABEL, STRATEGY_SHORT, SIDE_LABEL, ago, colombiaSessionOpen, fmtR, money, pct, signed, tone, when,
} from '../cloud/format';
import { EquityCurve } from './EquityCurve';

// «Resumen»: lo que se mira desde el celular en dos segundos. Orden fijo de importancia:
// 1) ¿el bot está vivo y haciendo lo que debe?  2) ¿cómo va la cuenta?  3) lo abierto  4) lo reciente  5) el sistema.

const ONLINE_MINUTES = 20;
const RANGES = [
  { key: '1d', label: '24 h', hours: 24 },
  { key: '7d', label: '7 días', hours: 24 * 7 },
  { key: '30d', label: '30 días', hours: 24 * 30 },
] as const;

type Tone = 'gain' | 'warn' | 'loss';

const HELPER_ABOUT: Record<string, string> = {
  MOTOR: 'Busca entradas en 5 activos, de lunes a viernes de 02:00 a 16:00',
  'H-B': 'Sigue la tendencia diaria y rebalancea cada cierto número de sesiones',
  copiloto: 'Puntúa cada señal de 0 a 100 por confluencia de factores; el motor solo opera las de 55 o más',
  guardian: 'Corre dentro de MetaTrader: mueve el breakeven y aplica su propio kill switch',
};

/** Una frase clara sobre el estado del bot, en orden de gravedad: lo peor primero. */
function describeStatus(st: CloudStatus, syncMinutes: number, syncText: string): { tone: Tone; title: string; detail: string } {
  if (st.risk?.locked) {
    return { tone: 'loss', title: 'Kill switch activo', detail: 'La pérdida del día llegó al límite. No abre nada más hoy; mañana vuelve solo.' };
  }
  if (syncMinutes > ONLINE_MINUTES) {
    return { tone: 'warn', title: 'El PC no responde', detail: `Lo último que envió fue ${syncText}. Las cifras son las de ese momento.` };
  }
  if (!st.mt5_connected) {
    return { tone: 'loss', title: 'MetaTrader desconectado', detail: 'El bot no puede operar hasta que MetaTrader vuelva a conectarse.' };
  }
  if (st.paused) {
    return { tone: 'warn', title: 'En pausa', detail: 'No abre posiciones nuevas. Las que están abiertas se siguen gestionando.' };
  }
  if (!st.autotrading) {
    return { tone: 'warn', title: 'Auto-trading apagado', detail: 'El bot no opera solo. Se enciende desde el panel local, en el PC.' };
  }
  return {
    tone: 'gain',
    title: `Operando solo en ${st.cuenta?.demo === false ? 'cuenta real' : 'demo'}`,
    detail: colombiaSessionOpen()
      ? 'Buscando entradas. Las posiciones abiertas se gestionan solas.'
      : 'Fuera de horario: el motor intradía vuelve a las 02:00, hora de Colombia.',
  };
}

function equityWindow(points: EquityPoint[], hours: number, now = Date.now()) {
  const from = now - hours * 3600_000;
  const inRange = points.filter((p) => new Date(p.t).getTime() >= from);
  if (inRange.length < 2) return { points: inRange, change: null as number | null, pct: null as number | null, partialFrom: null as string | null };
  const first = inRange[0];
  const last = inRange[inRange.length - 1];
  const change = last.equity - first.equity;
  // Si el primer punto está bien dentro del periodo, el bot es más nuevo que el periodo: se dice desde cuándo hay datos
  const partial = new Date(first.t).getTime() - from > Math.max(3600_000, hours * 3600_000 * 0.1);
  return { points: inRange, change, pct: first.equity ? (100 * change) / first.equity : null, partialFrom: partial ? first.t : null };
}

interface Plan { key: string; symbol: string; direction: string; strategy: string; open: boolean; profit: number; r: number | null; legs: number; at: string }

/** Las patas TP1/TP2 de una misma operación se muestran como UNA operación; su R es el promedio ponderado por volumen. */
function toPlans(trades: CloudTrade[]): Plan[] {
  const groups = new Map<string, CloudTrade[]>();
  for (const t of trades) {
    const key = `${t.strategy}:${t.group_id ?? t.ticket}`;
    groups.set(key, [...(groups.get(key) ?? []), t]);
  }
  return [...groups.entries()].map(([key, legs]) => {
    const closed = legs.filter((l) => l.status === 'CLOSED' && l.r_multiple != null);
    const vol = closed.reduce((a, l) => a + (l.volume ?? 1), 0);
    const r = closed.length ? closed.reduce((a, l) => a + (l.r_multiple ?? 0) * (l.volume ?? 1), 0) / vol : null;
    const times = legs.map((l) => l.close_time ?? l.open_time ?? '').filter(Boolean).sort();
    return {
      key, symbol: legs[0].symbol, direction: legs[0].direction, strategy: legs[0].strategy,
      open: legs.some((l) => l.status !== 'CLOSED'), profit: legs.reduce((a, l) => a + (l.profit ?? 0), 0),
      r, legs: legs.length, at: times[times.length - 1] ?? '',
    };
  }).sort((a, b) => b.at.localeCompare(a.at));
}

const Dot: React.FC<{ t: Tone | 'off'; live?: boolean }> = ({ t, live }) => (
  <span className={`dot ${t === 'gain' ? 'dot-gain' : t === 'warn' ? 'dot-warn' : t === 'loss' ? 'dot-loss' : ''} ${live ? 'dot-live' : ''}`} aria-hidden />
);

export const ResumenView: React.FC<{ bot: CloudBot; user: CloudUser; onMessage: (msg: string) => void }> = ({ bot, user, onMessage }) => {
  const { data, error, loading, pending } = bot;
  const isAdmin = user.role === 'admin';
  const [range, setRange] = useState<(typeof RANGES)[number]['key']>('7d');
  const st = data?.status ?? null;

  const cfg = RANGES.find((r) => r.key === range)!;
  const win = useMemo(() => equityWindow(data?.equity ?? [], cfg.hours), [data?.equity, cfg.hours]);
  const plans = useMemo(() => toPlans(data?.trades ?? []), [data?.trades]);

  const command = async (action: 'pausar' | 'reanudar') => {
    const ask = action === 'pausar' ? '¿Pausar las entradas nuevas? Las posiciones abiertas no se tocan.' : '¿Quitar la pausa?';
    if (!window.confirm(ask)) return;
    try {
      onMessage(`${await bot.send(action)}`);
    } catch (e) {
      onMessage(`No se envió la orden: ${(e as Error).message}`);
    }
  };

  if (!st) {
    return (
      <div className="stack">
        {error ? <div className="notice notice-warn">{error}</div> : <div className="card-empty">Cargando el bot…</div>}
      </div>
    );
  }

  const sync = ago(st.ts ?? data?.synced_at);
  const online = sync.minutes < ONLINE_MINUTES;
  const status = describeStatus(st, sync.minutes, sync.text);
  const pnl = st.risk?.daily_pnl_pct ?? 0;
  const limit = st.risk?.max_daily_loss_pct ?? 3;
  const used = Math.min(100, Math.max(0, (-pnl / limit) * 100));

  const problems: { label: string; ok: boolean; detail: string }[] = [
    { label: 'PC y motor', ok: online, detail: online ? `sincronizado ${sync.text}` : `sin datos ${sync.text}` },
    { label: 'MetaTrader', ok: st.mt5_connected, detail: st.mt5_connected ? 'conectado' : 'desconectado' },
    { label: 'EA Guardián', ok: Boolean(st.guardian), detail: st.guardian ? 'protegiendo las posiciones' : 'inactivo: falta el kill switch independiente' },
    { label: 'Algo Trading', ok: Boolean(st.cuenta?.algo_trading), detail: st.cuenta?.algo_trading ? 'encendido' : 'apagado en MetaTrader' },
  ];
  const failing = problems.filter((p) => !p.ok).length;

  const nextRebalance = (() => {
    const hb = st.strategies?.['H-B']?.symbols ?? {};
    const list = Object.entries(hb).filter(([, v]) => v.sesiones_para_rebalanceo != null) as [string, { sesiones_para_rebalanceo: number }][];
    list.sort((a, b) => a[1].sesiones_para_rebalanceo - b[1].sesiones_para_rebalanceo);
    return list[0] ? { symbol: list[0][0], n: list[0][1].sesiones_para_rebalanceo } : null;
  })();

  return (
    <div className="resumen">
      <div className="stack">
        {error && <div className="notice notice-warn">{error}</div>}

        <section className="hero" aria-label="Estado y cuenta">
          <div className="hero-status" role="status">
            <Dot t={status.tone} live={status.tone === 'gain'} />
            {status.title}
          </div>
          <p className="hero-sub">{status.detail}</p>

          <div className="hero-money">
            <div className="hero-equity">{money(st.account.equity)}<small>USD</small></div>
            <div className="hero-delta">
              {win.change == null ? (
                <span className="when">Aún no hay datos suficientes para el periodo</span>
              ) : (
                <>
                  <span className={tone(win.change)}>{signed(win.change)}</span>
                  <span className={tone(win.change)}>{pct(win.pct)}</span>
                  <span className="when">
                    {win.partialFrom ? `desde el ${when(win.partialFrom)}` : `en ${cfg.label.replace('24 h', 'las últimas 24 h')}`}
                  </span>
                </>
              )}
            </div>
          </div>

          {win.points.length >= 2 ? (
            <EquityCurve points={win.points} positive={(win.change ?? 0) >= 0} />
          ) : (
            <div className="curve-empty">La curva aparece cuando el bot junta unas horas de datos.</div>
          )}

          <div className="segmented" role="tablist" aria-label="Periodo de la curva" style={{ marginTop: 12 }}>
            {RANGES.map((r) => (
              <button key={r.key} role="tab" aria-selected={r.key === range} className={r.key === range ? 'active' : ''} onClick={() => setRange(r.key)}>
                {r.label}
              </button>
            ))}
          </div>

          <div className="hero-foot">
            <div className="limit-bar">
              <div className="muted">
                Hoy <b className={tone(pnl)}>{pct(pnl)}</b> · el bot se detiene al −{limit.toLocaleString('es-CO')} %
              </div>
              <div className="track" aria-hidden><div className={`fill ${st.risk?.locked ? 'bad' : ''}`} style={{ width: `${used}%` }} /></div>
            </div>
            {isAdmin && (
              st.paused || pending === 'pausar' ? (
                <button className="btn btn-primary" onClick={() => command('reanudar')} disabled={pending === 'reanudar'}>
                  <Play size={16} /> {pending === 'reanudar' ? 'Reanudando…' : 'Quitar la pausa'}
                </button>
              ) : (
                <button className="btn" onClick={() => command('pausar')} disabled={pending === 'pausar'}>
                  <Pause size={16} /> {pending === 'pausar' ? 'Pausa enviada…' : 'Pausar entradas'}
                </button>
              )
            )}
            <button className="btn-ghost" onClick={bot.reload} disabled={loading} aria-label="Actualizar datos" style={{ padding: '7px 10px' }}>
              <RefreshCw size={16} className={loading ? 'animate-spin' : undefined} />
            </button>
          </div>
          {isAdmin && pending && <div className="faint" style={{ marginTop: 8 }}>La orden «{pending}» está en camino: el PC la aplica en menos de un minuto.</div>}
        </section>

        <section className="card" aria-label="Posiciones abiertas">
          <h2 className="section-title">Posiciones abiertas <small>{st.positions.length}</small></h2>
          {st.positions.length === 0 ? (
            <p className="card-empty">No hay nada abierto ahora mismo.</p>
          ) : (
            <div className="rows">
              {st.positions.map((p, i) => (
                <div className="row" key={`${p.symbol}-${i}`}>
                  <div className="row-main">
                    <b>{p.symbol} <span className="muted">{SIDE_LABEL(p.type)}</span></b>
                    <span className="row-sub">{money(p.volume)} lotes, entró a {p.price_open}{p.is_breakeven ? ', stop en breakeven' : ''}</span>
                  </div>
                  <div className="row-end"><b className={tone(p.profit)}>{signed(p.profit)}</b></div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="card" aria-label="Sistema" style={{ paddingBottom: 0 }}>
          <details className="fold" open={failing > 0}>
            <summary>
              <span style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <Dot t={failing ? 'warn' : 'gain'} />
                {failing ? `Sistema: ${failing} ${failing === 1 ? 'aviso' : 'avisos'}` : 'Sistema: todo en orden'}
              </span>
              <ChevronDown size={18} className="chev" />
            </summary>
            <div className="fold-body">
              {problems.map((p) => (
                <div className="check" key={p.label}>
                  <Dot t={p.ok ? 'gain' : 'loss'} />
                  <span><b>{p.label}</b> {p.detail}</span>
                </div>
              ))}
              <div className="check">
                <Dot t="off" />
                <span><b>Cuenta</b> {st.cuenta?.demo ? 'demo' : 'real'} {st.cuenta?.login}{st.cuenta?.hedging ? ', de cobertura' : ''}</span>
              </div>
            </div>
          </details>
          <details className="fold">
            <summary>
              <span>Avisos recientes</span>
              <ChevronDown size={18} className="chev" />
            </summary>
            <div className="fold-body">
              {(data?.events ?? []).length === 0 && <p className="card-empty">Todavía no hay avisos.</p>}
              {(data?.events ?? []).slice(0, 12).map((e, i) => (
                <div className="event" key={i}>
                  <time>{when(e.ts)}</time>
                  <p>{e.text}</p>
                </div>
              ))}
            </div>
          </details>
        </section>
      </div>

      <div className="stack">
        <section className="card" aria-label="Ayudantes del bot">
          <h2 className="section-title">Ayudantes del bot</h2>
          <div className="rows">
            {Object.entries(st.strategies ?? {}).map(([key, s]) => {
              const stats = data?.stats?.[key];
              return (
                <div className="row" key={key} style={{ alignItems: 'flex-start' }}>
                  <div className="row-main">
                    <b>{STRATEGY_SHORT[key] ?? s.name}</b>
                    <span className="row-sub">{HELPER_ABOUT[key] ?? 'Estrategia del bot'}</span>
                    <span className="row-sub">
                      {stats?.n ? `${stats.n} ${stats.n === 1 ? 'operación' : 'operaciones'}, media ${fmtR(stats.avg_r)}` : 'Sin operaciones todavía'}
                    </span>
                    {key === 'H-B' && nextRebalance && (
                      <span className="row-sub">Próximo rebalanceo: {nextRebalance.symbol} en {nextRebalance.n} sesiones</span>
                    )}
                    {!s.can_send && <span className="row-sub warn">No opera: {s.send_reason}</span>}
                  </div>
                  <span className={`chip ${STAGE_CHIP[s.stage] ?? ''}`}>{STAGE_LABEL[s.stage] ?? s.stage}</span>
                </div>
              );
            })}
            <div className="row" style={{ alignItems: 'flex-start' }}>
              <div className="row-main">
                <b>Copiloto</b>
                <span className="row-sub">{HELPER_ABOUT.copiloto}</span>
              </div>
              <span className={`chip ${online && st.mt5_connected ? 'chip-gain' : 'chip-warn'}`}>{online && st.mt5_connected ? 'Activo' : 'Sin datos'}</span>
            </div>
            <div className="row" style={{ alignItems: 'flex-start' }}>
              <div className="row-main">
                <b>Guardián</b>
                <span className="row-sub">{HELPER_ABOUT.guardian}</span>
                {!st.guardian && <span className="row-sub warn">Inactivo: falta el kill switch independiente</span>}
              </div>
              <span className={`chip ${st.guardian ? 'chip-gain' : 'chip-warn'}`}>{st.guardian ? 'Activo' : 'Inactivo'}</span>
            </div>
          </div>
          <p className="faint" style={{ padding: '10px 0 12px', lineHeight: 1.5 }}>
            Todos funcionan con reglas fijas: ninguno usa inteligencia artificial. El vigilante (reinicia el motor si se
            cuelga) y las alertas de Telegram corren en el PC y no reportan su estado aquí.
          </p>
        </section>

        <section className="card" aria-label="Operaciones recientes">
          <h2 className="section-title">Operaciones recientes <small>{plans.length ? `${plans.length} en total` : ''}</small></h2>
          {plans.length === 0 ? (
            <p className="card-empty">El bot todavía no ha hecho ninguna operación.</p>
          ) : (
            <div className="rows">
              {plans.slice(0, 6).map((p) => (
                <div className="row" key={p.key}>
                  <div className="row-main">
                    <b>{p.symbol} <span className="muted">{SIDE_LABEL(p.direction)}</span></b>
                    <span className="row-sub">{STRATEGY_SHORT[p.strategy] ?? p.strategy}, {when(p.at)}{p.legs > 1 ? `, ${p.legs} patas` : ''}</span>
                  </div>
                  <div className="row-end">
                    {p.open ? <span className="chip chip-brass">abierta</span> : (
                      <>
                        <b className={tone(p.profit)}>{signed(p.profit)}</b>
                        <span className="faint">{fmtR(p.r)}</span>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
