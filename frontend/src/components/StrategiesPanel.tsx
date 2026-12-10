import React, { useState } from 'react';
import { Layers, Loader2 } from 'lucide-react';
import { apiFetch } from '../api';
import type { StrategyInfo, StrategyStage } from '../types';

const STAGE_LABEL: Record<StrategyStage, string> = {
  SOMBRA: 'Sombra',
  ENSAYO_DEMO: 'Ensayo en demo',
  REAL_MICRO: 'Real 0,25 %',
  REAL: 'Real 1 %',
};

const STAGE_COLOR: Record<StrategyStage, string> = {
  SOMBRA: '#94a3b8',
  ENSAYO_DEMO: '#38bdf8',
  REAL_MICRO: '#f59e0b',
  REAL: '#10b981',
};

const NEXT: Record<StrategyStage, StrategyStage | null> = {
  SOMBRA: 'ENSAYO_DEMO',
  ENSAYO_DEMO: 'REAL_MICRO',
  REAL_MICRO: 'REAL',
  REAL: null,
};

const fmtR = (r?: number | null) => (r == null ? '—' : `${r >= 0 ? '+' : ''}${r.toFixed(2)}R`);

interface Props {
  strategies?: Record<string, StrategyInfo>;
  readOnly: boolean;
  onMessage: (msg: string) => void;
}

/** Etapa de cada estrategia: subir lo decide el dueño (con las condiciones del motor); bajar a sombra, siempre. */
export const StrategiesPanel: React.FC<Props> = ({ strategies, readOnly, onMessage }) => {
  const [busy, setBusy] = useState<string | null>(null);
  if (!strategies) return null;

  const change = async (key: string, target: StrategyStage) => {
    const label = STAGE_LABEL[target];
    const warn = target === 'SOMBRA'
      ? `¿Pasar ${key} a sombra? Deja de enviar órdenes; las posiciones abiertas siguen con su SL y TP.`
      : `¿Pasar ${key} a «${label}»? Con el auto-trading encendido empezará a operar sola en esta cuenta.`;
    if (!window.confirm(warn)) return;
    setBusy(key);
    try {
      const res = await apiFetch(`/estrategias/${encodeURIComponent(key)}/etapa`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ etapa: target }),
      });
      const body = await res.json().catch(() => ({}));
      onMessage(res.ok ? `🎚️ ${key}: ${label}` : `No se cambió la etapa: ${body.detail ?? res.status}`);
    } catch (err: any) {
      onMessage(`Error: ${err.message}`);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="glass-panel" style={{ padding: '18px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <Layers size={18} color="#38bdf8" />
        <h2 style={{ fontSize: '1.05rem', fontWeight: 700, margin: 0 }}>Estrategias y etapas</h2>
      </div>
      <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)', lineHeight: 1.45 }}>
        Sombra mide sin operar. El ensayo opera solo en cuenta demo para medir la ejecución. Real exige evidencia,
        30 planes sin degradación y <span className="num-mono">MT5_ALLOW_REAL</span>. Si en vivo rinde claramente peor
        que lo esperado, vuelve sola a sombra.
      </div>
      {Object.entries(strategies).map(([key, s]) => {
        const next = NEXT[s.stage];
        return (
          <div key={key} style={{ border: '1px solid var(--border-subtle)', borderRadius: '10px', padding: '10px 12px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <strong style={{ fontSize: '0.85rem' }}>{s.name}</strong>
              <span className="chip" style={{ color: STAGE_COLOR[s.stage], borderColor: STAGE_COLOR[s.stage] }}>
                {STAGE_LABEL[s.stage]}
              </span>
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-secondary)', marginTop: '6px', lineHeight: 1.5 }}>
              {s.can_send ? '🟢 Puede enviar órdenes' : `⚪ No envía órdenes: ${s.send_reason}`}
              <br />
              En vivo en esta etapa: {s.live?.n ?? 0} planes · {fmtR(s.live?.avg_r)} (esperado {fmtR(s.expected_r)})
              {s.reason && <><br />Motivo: {s.reason}</>}
            </div>
            {s.symbols && Object.keys(s.symbols).length > 0 && (
              <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', marginTop: '6px' }}>
                {Object.entries(s.symbols).map(([sym, st]) => (
                  <div key={sym}><span className="num-mono">{sym}</span>: {st.estado}</div>
                ))}
              </div>
            )}
            {!readOnly && (
              <div style={{ display: 'flex', gap: '8px', marginTop: '8px', flexWrap: 'wrap' }}>
                {next && (
                  <button className="btn-ghost" disabled={busy === key} onClick={() => change(key, next)}>
                    {busy === key ? <Loader2 size={13} className="animate-spin" /> : null} Subir a {STAGE_LABEL[next]}
                  </button>
                )}
                {s.stage !== 'SOMBRA' && (
                  <button className="btn-ghost" disabled={busy === key} onClick={() => change(key, 'SOMBRA')}>
                    Volver a sombra
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};
