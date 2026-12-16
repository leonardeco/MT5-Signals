import React, { useState } from 'react';
import type { AccountInfo, RiskStatus } from '../types';
import { ShieldAlert, ShieldCheck, Activity, RefreshCw, Settings } from 'lucide-react';
import { apiFetch, DEFAULT_API_BASE, getApiBase, getToken, setApiBase, setToken } from '../api';

interface HeaderProps {
  account: AccountInfo | null;
  risk: RiskStatus | null;
  autotrading: boolean;
  wsConnected: boolean;
  engineLocked?: boolean;
  mt5Connected?: boolean;
  canTrade?: boolean;
  onResetRisk: () => void;
  onToggleAutoTrading: (enabled: boolean) => void;
}

export const Header: React.FC<HeaderProps> = ({
  account,
  risk,
  autotrading,
  wsConnected,
  engineLocked = false,
  mt5Connected = false,
  canTrade = true,
  onResetRisk,
  onToggleAutoTrading
}) => {
  const isProfitPos = (account?.profit ?? 0) >= 0;
  const isRiskLocked = risk?.locked ?? false;
  const switchDisabled = isRiskLocked || !canTrade || !wsConnected;
  const [apiOpen, setApiOpen] = useState(false);
  const [apiDraft, setApiDraft] = useState(getApiBase);
  const [phoneKey, setPhoneKey] = useState('');
  const [tokenDraft, setTokenDraft] = useState(getToken);

  const openSettings = () => {
    setApiDraft(getApiBase());
    setTokenDraft(getToken());
    setApiOpen((open) => !open);
    apiFetch('/view-access')
      .then((res) => (res.ok ? res.json() : null))
      .then((body) => setPhoneKey(body?.token ?? ''))
      .catch(() => setPhoneKey(''));
  };
  const money = (n?: number) => (n ?? 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  return (
    <header className="glass-panel app-header" style={{ padding: '16px 24px', marginBottom: '20px' }}>
      <div className="app-header-row" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '16px' }}>
        
        {/* La marca ya está en la barra superior: aquí solo el estado de la cuenta, en una frase */}
        <div className="app-brand" style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
          <h1 style={{ fontSize: 'var(--fs-lg)', fontWeight: 700, margin: 0 }}>Cuenta</h1>
          <div className="app-status" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px', fontSize: 'var(--fs-sm)' }}>
            <span className={`dot ${wsConnected ? (mt5Connected ? 'dot-gain' : 'dot-warn') : 'dot-loss'}`} aria-hidden />
            <span style={{ color: wsConnected ? (mt5Connected ? 'var(--gain)' : 'var(--warn)') : 'var(--loss)', fontWeight: 600 }}>
              {engineLocked
                ? 'Falta la clave del motor'
                : !wsConnected
                  ? 'Buscando el motor…'
                  : mt5Connected ? 'MetaTrader recibiendo precios' : 'Sin precios reales: abre MetaTrader 5 en este PC'}
            </span>
            <span className="faint">{autotrading ? 'Auto-trading activo' : 'Modo manual'}{wsConnected && !canTrade ? ', solo lectura' : ''}</span>
          </div>
        </div>

        {/* Telemetry Numbers & Controls */}
        <div className="app-header-tools" style={{ display: 'flex', alignItems: 'center', gap: '18px', flexWrap: 'wrap' }}>
          
          {/* Account Metrics */}
          <div className="account-metrics" style={{
            display: 'flex',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '8px 16px',
            maxWidth: '100%',
            background: 'var(--bg-inset)',
            padding: '8px 16px',
            borderRadius: '10px',
            border: '1px solid var(--border-subtle)'
          }}>
            <div>
              <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Balance</div>
              <div className="num-mono" style={{ fontSize: '1.05rem', fontWeight: 700, color: '#EAF0F2' }}>
                ${money(account?.balance)}
              </div>
            </div>

            <div className="metric-sep" style={{ width: '1px', height: '24px', background: 'var(--border-subtle)' }} />

            <div>
              <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Equidad</div>
              <div className="num-mono" style={{ fontSize: '1.05rem', fontWeight: 700, color: '#D9B36B' }}>
                ${money(account?.equity)}
              </div>
            </div>

            <div className="metric-sep" style={{ width: '1px', height: '24px', background: 'var(--border-subtle)' }} />

            <div>
              <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Flotante PnL</div>
              <div className="num-mono" style={{
                fontSize: '1.05rem',
                fontWeight: 700,
                color: isProfitPos ? 'var(--accent-buy)' : 'var(--accent-sell)'
              }}>
                {isProfitPos ? '+' : ''}${money(account?.profit)}
              </div>
            </div>

            <div className="metric-sep" style={{ width: '1px', height: '24px', background: 'var(--border-subtle)' }} />

            <div>
              <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Margen libre</div>
              <div className="num-mono" style={{ fontSize: '1.05rem', fontWeight: 700, color: '#DCE5E9' }}>
                ${money(account?.free_margin)}
              </div>
            </div>
          </div>

          {/* Kill Switch Risk Guardian */}
          <div className="kill-pill" style={{
            display: 'flex',
            alignItems: 'center',
            gap: '12px',
            padding: '8px 14px',
            borderRadius: '10px',
            background: isRiskLocked ? 'rgba(242,122,114,0.15)' : 'rgba(95,207,160,0.08)',
            border: isRiskLocked ? '1px solid #F27A72' : '1px solid rgba(95,207,160,0.2)'
          }}>
            {isRiskLocked ? <ShieldAlert size={20} color="#F27A72" /> : <ShieldCheck size={20} color="#5FCFA0" />}
            <div>
              <div style={{ fontSize: '0.68rem', color: 'var(--text-muted)' }}>
                Kill switch, límite del día −{risk?.max_daily_loss_pct ?? 3} %
              </div>
              <div className="num-mono" style={{
                fontSize: '0.9rem',
                fontWeight: 700,
                color: (risk?.daily_pnl_pct ?? 0) < 0 ? '#F27A72' : '#5FCFA0'
              }}>
                PnL hoy: {(risk?.daily_pnl ?? 0) >= 0 ? '+' : ''}${money(risk?.daily_pnl)} ({(risk?.daily_pnl_pct ?? 0) >= 0 ? '+' : ''}{risk?.daily_pnl_pct?.toFixed(2) ?? '0.00'}%)
              </div>
            </div>

            {isRiskLocked && canTrade && (
              <button
                onClick={onResetRisk}
                title="Restablecer Kill Switch"
                style={{
                  padding: '6px 10px',
                  borderRadius: '6px',
                  border: 'none',
                  background: '#F27A72',
                  color: '#EAF0F2',
                  fontSize: '0.75rem',
                  fontWeight: 700,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '4px'
                }}
              >
                <RefreshCw size={12} />
                Desbloquear
              </button>
            )}
          </div>

          <div className="app-actions">
          {/* Auto-Trading Master Switch */}
          <button
            onClick={() => onToggleAutoTrading(!autotrading)}
            disabled={switchDisabled}
            title={!canTrade ? 'Solo lectura: el auto-trading se maneja desde el panel local' : undefined}
            className="app-trade-btn"
            style={{
              padding: '10px 18px',
              borderRadius: '10px',
              border: 'none',
              background: switchDisabled
                ? '#3A4A53'
                : autotrading
                ? 'linear-gradient(135deg, #5FCFA0 0%, #3FAE82 100%)'
                : 'linear-gradient(135deg, #D9B36B 0%, #A27F3F 100%)',
              color: '#EAF0F2',
              fontWeight: 700,
              fontSize: '0.85rem',
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              boxShadow: autotrading ? '0 4px 14px rgba(95,207,160,0.4)' : '0 4px 14px rgba(217,179,107,0.3)',
              cursor: switchDisabled ? 'not-allowed' : 'pointer'
            }}
          >
            <Activity size={16} />
            {autotrading ? 'Auto-trading activo' : 'Activar auto-trading'}
          </button>

          <div style={{ position: 'relative' }}>
            <button
              onClick={openSettings}
              title="Dirección y clave del motor"
              style={{
                padding: '10px',
                borderRadius: '10px',
                border: '1px solid var(--border-subtle)',
                background: 'var(--bg-inset)',
                color: '#DCE5E9',
                display: 'flex',
              }}
            >
              <Settings size={16} />
            </button>
            {apiOpen && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  setApiBase(apiDraft);
                  setToken(tokenDraft);
                  window.location.reload();
                }}
                className="settings-pop"
                style={{
                  padding: '12px',
                  borderRadius: '10px',
                  background: '#182126',
                  border: '1px solid var(--border-subtle)',
                  boxShadow: '0 12px 40px rgba(0,0,0,0.45)',
                }}
              >
                {phoneKey && (
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', marginBottom: '10px' }}>
                    Clave del celular, para ver las señales en https://mt5-signals.vercel.app fuera de casa.
                    Desde el celular no se opera.
                    <div className="num-mono" style={{ marginTop: '4px', color: '#EAF0F2', wordBreak: 'break-all' }}>{phoneKey}</div>
                  </div>
                )}
                <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', marginBottom: '8px' }}>
                  Dirección del motor. En este PC es {DEFAULT_API_BASE}; deja el campo vacío para volver a ella.
                </div>
                <input
                  value={apiDraft}
                  onChange={(e) => setApiDraft(e.target.value)}
                  spellCheck={false}
                  style={{
                    width: '100%',
                    padding: '8px 10px',
                    borderRadius: '8px',
                    border: '1px solid var(--border-subtle)',
                    background: '#0C1114',
                    color: '#EAF0F2',
                    fontFamily: 'var(--font-mono)',
                    fontSize: '0.78rem',
                  }}
                />
                <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', margin: '10px 0 8px' }}>
                  Clave del motor (solo si está en un VPS). Se guarda únicamente en este navegador.
                </div>
                <input
                  type="password"
                  value={tokenDraft}
                  onChange={(e) => setTokenDraft(e.target.value)}
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="vacío = sin clave"
                  style={{
                    width: '100%',
                    padding: '8px 10px',
                    borderRadius: '8px',
                    border: '1px solid var(--border-subtle)',
                    background: '#0C1114',
                    color: '#EAF0F2',
                    fontFamily: 'var(--font-mono)',
                    fontSize: '0.78rem',
                  }}
                />
                <button
                  type="submit"
                  style={{
                    marginTop: '8px',
                    padding: '6px 12px',
                    borderRadius: '8px',
                    border: 'none',
                    background: '#B8924A',
                    color: '#EAF0F2',
                    fontWeight: 700,
                    fontSize: '0.75rem',
                  }}
                >
                  Guardar y recargar
                </button>
              </form>
            )}
          </div>
          </div>

        </div>
      </div>
    </header>
  );
};
