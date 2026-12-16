import React from 'react';
import type { BotMode, TradingSignal, BotLog } from '../types';
import { Bot, Terminal, Shield, Clock, Globe } from 'lucide-react';

// Igual que min_score_map en quant_bot_copilot.py (PARIDAD = 55, mismo umbral que backtest.py y forward.py)
const MODE_MIN_SCORE: Record<BotMode, number> = { PARIDAD: 55, DYNAMIC: 65, INSTITUTIONAL: 75, SNIPER: 85 };

interface BotCopilotProps {
  selectedSignal?: TradingSignal;
  botMode: BotMode;
  botLogs: BotLog[];
  onChangeMode: (mode: BotMode) => void;
}

export const BotCopilotPanel: React.FC<BotCopilotProps> = ({
  selectedSignal,
  botMode,
  botLogs,
  onChangeMode
}) => {
  const pillars = selectedSignal?.pillars ?? {
    macro_h1: 0,
    structure_m15: 0,
    smc_liquidity: 0,
    momentum: 0,
    execution_cost: 0
  };

  const getLogBadgeStyle = (level: string) => {
    switch (level) {
      case 'CRITICAL': return { bg: 'rgba(242,122,114,0.2)', text: '#F27A72' };
      case 'PROFIT': return { bg: 'rgba(95,207,160,0.2)', text: '#5FCFA0' };
      case 'SIGNAL': return { bg: 'rgba(217,179,107,0.2)', text: '#D9B36B' };
      case 'TRADE': return { bg: 'rgba(169,155,214,0.2)', text: '#BDB1E2' };
      case 'SYSTEM': return { bg: 'rgba(242,166,90,0.2)', text: '#F2A65A' };
      default: return { bg: 'rgba(126,142,150,0.2)', text: '#A3B1B8' };
    }
  };

  return (
    <div className="glass-panel" style={{ padding: '18px', display: 'flex', flexDirection: 'column', gap: '16px' }}>
      
      {/* Bot Copilot Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Bot size={20} color="#D9B36B" />
          <h2 style={{ fontSize: '1.05rem', fontWeight: 700, margin: 0 }}>
            QuantBot Copilot
          </h2>
        </div>

        {/* Mode Selector */}
        <div style={{ display: 'flex', gap: '4px', background: 'var(--bg-inset)', padding: '3px', borderRadius: '8px', flexWrap: 'wrap' }}>
          {(['PARIDAD', 'DYNAMIC', 'INSTITUTIONAL', 'SNIPER'] as const).map((mode) => (
            <button
              key={mode}
              onClick={() => onChangeMode(mode)}
              title={mode === 'PARIDAD'
                ? 'Score mínimo 55: mismo umbral que el backtest y la prueba a futuro (paridad exacta en ENSAYO_DEMO).'
                : `Score mínimo ${MODE_MIN_SCORE[mode]}. Solo filtra cantidad: en el backtest un score más alto no dio mejores resultados.`}
              style={{
                padding: '4px 8px',
                borderRadius: '6px',
                border: 'none',
                background: botMode === mode ? 'linear-gradient(135deg, #B8924A 0%, #B8924A 100%)' : 'transparent',
                color: botMode === mode ? '#EAF0F2' : 'var(--text-muted)',
                fontSize: '0.68rem',
                fontWeight: 700,
                letterSpacing: '0.02em',
              }}
            >
              {mode}
            </button>
          ))}
        </div>
      </div>

      {/* 5 Confluence Pillars Breakdown */}
      <div style={{
        background: 'var(--bg-inset)',
        padding: '14px',
        borderRadius: '10px',
        border: '1px solid var(--border-subtle)'
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
          <span style={{ fontSize: '0.78rem', fontWeight: 700, color: '#EAF0F2' }}>
            Desglose de Confluencia: {selectedSignal?.symbol ?? 'Seleccione activo'}
          </span>
          <span className="num-mono" style={{ fontSize: '0.85rem', fontWeight: 800, color: '#D9B36B' }}>
            {selectedSignal?.score ?? 0}/100
          </span>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.68rem', color: 'var(--text-secondary)', marginBottom: '3px' }}>
              <span>1. Macro Tendencia H1 (EMA 50/200)</span>
              <span className="num-mono">{pillars.macro_h1}/25 pts</span>
            </div>
            <div style={{ width: '100%', height: '4px', background: 'rgba(255, 255, 255, 0.05)', borderRadius: '2px' }}>
              <div style={{ width: `${(pillars.macro_h1 / 25) * 100}%`, height: '100%', background: '#D9B36B', borderRadius: '2px' }} />
            </div>
          </div>

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.68rem', color: 'var(--text-secondary)', marginBottom: '3px' }}>
              <span>2. Estructura M15 y Pullback (EMA 21)</span>
              <span className="num-mono">{pillars.structure_m15}/25 pts</span>
            </div>
            <div style={{ width: '100%', height: '4px', background: 'rgba(255, 255, 255, 0.05)', borderRadius: '2px' }}>
              <div style={{ width: `${(pillars.structure_m15 / 25) * 100}%`, height: '100%', background: '#A99BD6', borderRadius: '2px' }} />
            </div>
          </div>

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.68rem', color: 'var(--text-secondary)', marginBottom: '3px' }}>
              <span>3. Smart Money: Barrido de Liquidez & FVG</span>
              <span className="num-mono">{pillars.smc_liquidity}/25 pts</span>
            </div>
            <div style={{ width: '100%', height: '4px', background: 'rgba(255, 255, 255, 0.05)', borderRadius: '2px' }}>
              <div style={{ width: `${(pillars.smc_liquidity / 25) * 100}%`, height: '100%', background: '#5FCFA0', borderRadius: '2px' }} />
            </div>
          </div>

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.68rem', color: 'var(--text-secondary)', marginBottom: '3px' }}>
              <span>4. Momentum: Histograma MACD & RSI Sano</span>
              <span className="num-mono">{pillars.momentum}/20 pts</span>
            </div>
            <div style={{ width: '100%', height: '4px', background: 'rgba(255, 255, 255, 0.05)', borderRadius: '2px' }}>
              <div style={{ width: `${(pillars.momentum / 20) * 100}%`, height: '100%', background: '#F2A65A', borderRadius: '2px' }} />
            </div>
          </div>

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.68rem', color: 'var(--text-secondary)', marginBottom: '3px' }}>
              <span>5. Fuerza ADX + Volumen (sin spread alto)</span>
              <span className="num-mono">{pillars.execution_cost}/15 pts</span>
            </div>
            <div style={{ width: '100%', height: '4px', background: 'rgba(255, 255, 255, 0.05)', borderRadius: '2px' }}>
              <div style={{ width: `${(pillars.execution_cost / 15) * 100}%`, height: '100%', background: '#7E8E96', borderRadius: '2px' }} />
            </div>
          </div>

        </div>
      </div>

      {/* Market Environment Filter Status */}
      <div style={{
        background: 'var(--bg-inset)',
        padding: '12px',
        borderRadius: '10px',
        border: '1px solid var(--border-subtle)',
        fontSize: '0.73rem',
        display: 'flex',
        flexDirection: 'column',
        gap: '6px'
      }}>
        <div style={{ fontWeight: 700, color: '#EAF0F2', display: 'flex', alignItems: 'center', gap: '6px' }}>
          <Shield size={14} color="#5FCFA0" />
          <span>Filtros de Entorno de Mercado</span>
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span style={{ color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '4px' }}>
            <Clock size={12} /> Horario Operativo:
          </span>
          <span style={{ color: selectedSignal?.environment?.session_ok ? '#5FCFA0' : '#F2A65A', fontWeight: 600 }}>
            {selectedSignal?.environment?.session_message ?? 'Sesión activa'}
          </span>
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span style={{ color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '4px' }}>
            <Globe size={12} /> Noticias de Alto Impacto:
          </span>
          <span style={{ color: selectedSignal?.environment?.news_blocked ? '#F27A72' : '#5FCFA0', fontWeight: 600 }}>
            {selectedSignal?.environment?.news_message ?? 'Sin bloqueos'}
          </span>
        </div>

        {selectedSignal?.environment?.next_event && (
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
            <span style={{ color: 'var(--text-muted)' }}>Próximo dato:</span>
            <span style={{ fontWeight: 600, textAlign: 'right', color: '#EAF0F2' }}>
              {selectedSignal.environment.next_event.country} {selectedSignal.environment.next_event.title}
              {' · '}
              {selectedSignal.environment.next_event.minutes} min
            </span>
          </div>
        )}
      </div>

      {/* Real-time Copilot Activity Logs */}
      <div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '8px' }}>
          <Terminal size={14} color="#D9B36B" />
          <span style={{ fontSize: '0.78rem', fontWeight: 700, color: '#EAF0F2' }}>
            Bitácora en Vivo del Copilot
          </span>
        </div>

        <div style={{
          background: '#0A0F11',
          padding: '10px',
          borderRadius: '8px',
          border: '1px solid rgba(255, 255, 255, 0.05)',
          maxHeight: '170px',
          overflowY: 'auto',
          display: 'flex',
          flexDirection: 'column',
          gap: '6px'
        }}>
          {botLogs.length === 0 ? (
            <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', textAlign: 'center', padding: '12px' }}>
              Esperando eventos del motor de trading...
            </div>
          ) : (
            botLogs.map((log, i) => {
              const badge = getLogBadgeStyle(log.level);
              return (
                <div
                  key={i}
                  style={{
                    fontSize: '0.72rem',
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: '6px',
                    borderLeft: `2px solid ${badge.text}`,
                    paddingLeft: '6px',
                    lineHeight: '1.3'
                  }}
                >
                  <span className="num-mono" style={{ color: 'var(--text-muted)', fontSize: '0.65rem' }}>
                    [{log.time}]
                  </span>
                  <span style={{
                    fontSize: '0.6rem',
                    fontWeight: 700,
                    padding: '1px 4px',
                    borderRadius: '3px',
                    background: badge.bg,
                    color: badge.text
                  }}>
                    {log.level}
                  </span>
                  <span style={{ color: '#C7D2D7' }}>{log.message}</span>
                </div>
              );
            })
          )}
        </div>
      </div>

    </div>
  );
};
