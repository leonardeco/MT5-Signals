import React from 'react';
import { ChevronDown } from 'lucide-react';
import type { CloudBot, ForwardRow } from '../cloud/useCloudBot';
import { DECISION_SAMPLE, STRATEGY_SHORT, fmtR, signed, tone } from '../cloud/format';

// «Análisis»: ¿hay ventaja de verdad? Una estrategia solo merece dinero real con muestra suficiente y t ≥ 2.
// En lugar de una tabla de cifras, se muestra cuánto falta para poder decidir.

const GATE_T = 2;

function verdict(row: ForwardRow | undefined, needed: number): { tone: 'warn' | 'gain' | 'loss'; text: string } {
  const n = row?.n ?? 0;
  if (n < needed) return { tone: 'warn', text: `Todavía no se puede decidir: faltan ${needed - n} operaciones.` };
  const pass = (row?.avg_r ?? 0) > 0 && (row?.t_stat ?? 0) >= GATE_T;
  return pass
    ? { tone: 'gain', text: 'Pasa la puerta: tiene sentido plantear dinero real con lote mínimo, con tu autorización.' }
    : { tone: 'loss', text: 'No pasa la puerta: con esta muestra no hay ventaja demostrada.' };
}

export const AnalisisCloudView: React.FC<{ bot: CloudBot }> = ({ bot }) => {
  const forward = bot.data?.forward;
  const strategies = bot.data?.status?.strategies ?? {};

  if (!bot.data) return <div className="card-empty">Cargando…</div>;

  return (
    <div className="stack" style={{ maxWidth: 760, margin: '0 auto' }}>
      <header>
        <h1 style={{ fontSize: 'var(--fs-xl)', fontWeight: 700 }}>Prueba a futuro</h1>
        <p className="muted" style={{ marginTop: 6, fontSize: 'var(--fs-md)' }}>
          Son datos posteriores al 15 de octubre de 2026, con las reglas congeladas: no se pueden ajustar viendo los
          resultados. Es la única evidencia limpia de si cada estrategia tiene ventaja.
        </p>
      </header>

      {(['MOTOR', 'H-B'] as const).map((key) => {
        const row = forward?.[key];
        const needed = DECISION_SAMPLE[key];
        const n = row?.n ?? 0;
        const share = Math.min(100, (n / needed) * 100);
        const v = verdict(row, needed);
        const expected = strategies[key]?.expected_r;
        return (
          <section className="card" key={key} style={{ paddingBottom: 16 }}>
            <h2 className="section-title">{STRATEGY_SHORT[key]}</h2>

            <div style={{ margin: '10px 0 4px', display: 'flex', justifyContent: 'space-between', gap: 12 }}>
              <span><b style={{ fontSize: 'var(--fs-lg)' }}>{n}</b> <span className="muted">de {needed} operaciones para decidir</span></span>
              <span className="faint">{Math.round(share)} %</span>
            </div>
            <div className="limit-bar" style={{ marginBottom: 12 }}>
              <div className="track" aria-hidden><div className="fill" style={{ width: `${share}%`, background: 'var(--brass)' }} /></div>
            </div>

            <div className="rows">
              <div className="row">
                <span className="row-main"><b>Resultado medio</b><span className="row-sub">por operación, en veces lo arriesgado</span></span>
                <div className="row-end">
                  <b className={tone(row?.avg_r)}>{fmtR(row?.avg_r)}</b>
                  {expected != null && <span className="faint">el backtest esperaba {fmtR(expected)}</span>}
                </div>
              </div>
              <div className="row">
                <span className="row-main"><b>Fiabilidad</b><span className="row-sub">hace falta 2,00 o más</span></span>
                <div className="row-end"><b>{row?.t_stat != null ? signed(row.t_stat) : '—'}</b></div>
              </div>
            </div>

            <p className={v.tone} style={{ marginTop: 12, fontSize: 'var(--fs-sm)', fontWeight: 600 }}>{v.text}</p>
          </section>
        );
      })}

      <section className="card" style={{ paddingBottom: 0 }}>
        <details className="fold">
          <summary><span>Cómo leer estas cifras</span><ChevronDown size={18} className="chev" /></summary>
          <div className="fold-body muted" style={{ lineHeight: 1.6 }}>
            <p><b style={{ color: 'var(--text-1)' }}>R</b> mide el resultado en veces lo arriesgado: +1 R es ganar lo mismo que se arriesgaba, −1 R es perderlo todo (el stop).</p>
            <p style={{ marginTop: 8 }}><b style={{ color: 'var(--text-1)' }}>Fiabilidad</b> compara el resultado medio con el ruido del azar. Con pocas operaciones casi cualquier resultado puede ser suerte; por debajo de 2,00 no se puede distinguir de ella.</p>
            <p style={{ marginTop: 8 }}>Por eso el bot opera solo en una cuenta demo: sirve para medir cómo se ejecuta todo, sin arriesgar dinero, mientras llega la muestra.</p>
          </div>
        </details>
      </section>
    </div>
  );
};
