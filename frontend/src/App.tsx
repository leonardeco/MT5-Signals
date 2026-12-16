import React, { useCallback, useEffect, useState, useRef } from 'react';
import type { BotMode, MarketUpdate, MarketVerdict, TradingSignal } from './types';
import { Header } from './components/Header';
import { LightweightChart } from './components/LightweightChart';
import { SignalsPanel } from './components/SignalsPanel';
import { BotCopilotPanel } from './components/BotCopilotPanel';
import { PositionsPanel } from './components/PositionsPanel';
import { JournalPanel } from './components/JournalPanel';
import { BacktestPanel } from './components/BacktestPanel';
import { ForwardPanel } from './components/ForwardPanel';
import { StrategiesPanel } from './components/StrategiesPanel';
import { AuthView } from './components/AuthView';
import { AdminUsersView } from './components/AdminUsersView';
import { AppShell } from './components/AppShell';
import type { NavItem } from './components/AppShell';
import { ResumenView } from './components/ResumenView';
import { AnalisisCloudView } from './components/AnalisisCloudView';
import { useCloudBot } from './cloud/useCloudBot';
import { ago } from './cloud/format';
import {
  Activity, AlertTriangle, Eye, FlaskConical, Info, LayoutDashboard, Loader2, Lock, RefreshCw, SlidersHorizontal, Users,
} from 'lucide-react';
import {
  apiFetch, checkEngine, fetchRemoteMarket, fetchSessionUser, getApiBase, LOCAL_PANEL_URL,
  logoutSession, openSocket as openEngineSocket,
} from './api';
import type { CloudUser, EngineStatus } from './api';

const WATCHLIST = ['XAUUSD', 'EURUSD', 'GBPUSD', 'US100', 'USDJPY'];

const VERDICT_CLASS: Record<MarketVerdict['status'], string> = {
  ENTRADA: 'notice-ok',
  NO_OPERAR: 'notice-warn',
  ESPERAR: 'notice-warn',
  SIN_DATOS: 'notice-warn',
};

function VerdictBanner({ verdict }: { verdict: MarketVerdict }) {
  return (
    <div className={`notice ${VERDICT_CLASS[verdict.status]}`}>
      <div>
        <strong>{verdict.headline}</strong>
        <div>{verdict.detail}</div>
      </div>
    </div>
  );
}

const EMPTY_MARKET: MarketUpdate = {
  type: 'MARKET_UPDATE',
  account: { balance: 0, equity: 0, profit: 0 },
  risk: {
    locked: false,
    starting_balance: 0,
    current_equity: 0,
    current_balance: 0,
    daily_pnl: 0,
    daily_pnl_pct: 0,
    lock_reason: '',
    max_daily_loss_pct: 3.0,
  },
  autotrading: false,
  bot_logs: [],
  bot_mode: 'PARIDAD',
  signals: [],
  positions: [],
};

const ICON = { size: 20, strokeWidth: 1.8 };
const CLOUD_TABS = ['resumen', 'mercado', 'analisis', 'usuarios'] as const;
const LOCAL_TABS = ['control', 'mercado', 'analisis'] as const;

export const App: React.FC = () => {
  const [marketData, setMarketData] = useState<MarketUpdate>(EMPTY_MARKET);

  const [selectedSymbol, setSelectedSymbol] = useState<string>('XAUUSD');
  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const [engine, setEngine] = useState<EngineStatus>({ state: 'checking', canTrade: false, localPanel: LOCAL_PANEL_URL });
  const [retryKey, setRetryKey] = useState(0);
  const toastTimeoutRef = useRef<any>(null);
  const remote = engine.state === 'remote';
  const engineOk = engine.state === 'ok' || remote;
  const readOnly = remote || (engine.state === 'ok' && !engine.canTrade);
  const isLocalPanel = ['localhost', '127.0.0.1'].includes(window.location.hostname);
  const [cloudUser, setCloudUser] = useState<CloudUser | null>(null);
  const [authChecking, setAuthChecking] = useState<boolean>(!isLocalPanel);

  // Web publicada: Resumen · Mercado · Análisis (+ Usuarios si es admin). Panel local: Control · Mercado · Análisis.
  const allowed: readonly string[] = isLocalPanel
    ? LOCAL_TABS
    : cloudUser?.role === 'admin' ? CLOUD_TABS : CLOUD_TABS.filter((t) => t !== 'usuarios');
  const defaultTab = isLocalPanel ? 'control' : 'resumen';
  const [savedTab, setSavedTab] = useState<string>(() => {
    try { return localStorage.getItem('mt5quant.tab') ?? ''; } catch { return ''; }
  });
  const tab = allowed.includes(savedTab) ? savedTab : defaultTab;
  const chooseTab = (t: string) => {
    setSavedTab(t);
    try { localStorage.setItem('mt5quant.tab', t); } catch { /* sin almacenamiento */ }
    window.scrollTo({ top: 0 });
  };

  const dropSession = useCallback(() => setCloudUser(null), []);
  const bot = useCloudBot(isLocalPanel ? null : cloudUser, dropSession);

  useEffect(() => {
    if (isLocalPanel) return;
    let active = true;
    fetchSessionUser().then((u) => {
      if (!active) return;
      setCloudUser(u);
      setAuthChecking(false);
    });
    return () => { active = false; };
  }, [isLocalPanel]);

  const handleLogout = async () => {
    await logoutSession();
    setCloudUser(null);
    setSavedTab('');
  };

  const showToast = (msg: string) => {
    setToastMessage(msg);
    if (toastTimeoutRef.current) clearTimeout(toastTimeoutRef.current);
    toastTimeoutRef.current = setTimeout(() => setToastMessage(null), 6000);
  };

  // Los datos en vivo del mercado solo se piden donde se ven: en la nube, la pestaña Mercado; en local, siempre.
  const needsLive = isLocalPanel || (Boolean(cloudUser) && tab === 'mercado');

  useEffect(() => {
    if (!needsLive) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let wsAlive = false;

    const apply = (payload: { type?: string }) => {
      if (payload.type === 'MARKET_UPDATE') setMarketData(payload as MarketUpdate);
    };

    const openSocket = () => {
      if (closed || ws) return;
      const sock = openEngineSocket('/ws/signals');
      ws = sock;
      sock.onopen = () => { wsAlive = true; };
      sock.onmessage = (event) => {
        try {
          apply(JSON.parse(event.data));
        } catch (e) {
          console.error('Error parsing market update:', e);
        }
      };
      sock.onclose = () => {
        wsAlive = false;
        if (ws === sock) ws = null;
      };
      sock.onerror = () => sock.close();
    };

    // Sin WebSocket vivo: confirmar que en esa dirección responde este motor y no otra API, y leer por HTTP
    const tick = async () => {
      if (wsAlive) return;
      const status = await checkEngine();
      if (closed) return;
      if (status.state !== 'ok') {
        // Solo si el motor no responde: un motor que pide su clave (VPS) se atiende con su propio aviso
        const unreachable = status.state === 'offline' || status.state === 'foreign';
        if (unreachable && !isLocalPanel) {
          const view = await fetchRemoteMarket();
          if (closed) return;
          if (view.kind === 'market') {
            setEngine({ state: 'remote', canTrade: false, localPanel: LOCAL_PANEL_URL });
            apply(view.market);
            return;
          }
          if (view.kind === 'needs-key' || view.kind === 'waiting') {
            setEngine({ state: 'waiting', canTrade: false, localPanel: LOCAL_PANEL_URL });
            setMarketData(EMPTY_MARKET);
            return;
          }
        }
        setEngine(status);
        setMarketData(EMPTY_MARKET);
        return;
      }
      // Motor en línea: sin guardar este estado la cabecera decía «sin motor» y no salían sus avisos
      setEngine((prev) => (prev.state === 'ok' && prev.canTrade === status.canTrade ? prev : status));
      openSocket();
      try {
        const res = await apiFetch('/market', { cache: 'no-store' });
        if (res.ok && !closed) apply(await res.json());
      } catch {
        /* el siguiente ciclo lo vuelve a intentar */
      }
    };

    tick();
    const timer = window.setInterval(tick, 3000);

    return () => {
      closed = true;
      window.clearInterval(timer);
      ws?.close();
    };
  }, [retryKey, isLocalPanel, needsLive]);

  const postAction = async (path: string, body?: unknown) => {
    const res = await apiFetch(path, {
      method: 'POST',
      ...(body === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Error ${res.status}`);
    return data;
  };

  const handleResetRisk = async () => {
    if (!window.confirm('El bloqueo corta el día a propósito. ¿Desbloquear el kill switch y volver a permitir órdenes?')) return;
    try {
      await postAction('/risk/reset');
      showToast('Kill switch reiniciado');
    } catch (err: any) {
      showToast(`No se pudo reiniciar: ${err.message}`);
    }
  };

  const handleToggleAutoTrading = async (enabled: boolean) => {
    try {
      await postAction('/bot/autotrading', { enabled });
      showToast(enabled ? 'Auto-trading activado' : 'Auto-trading en pausa');
    } catch (err: any) {
      showToast(`Aviso: ${err.message}`);
    }
  };

  const handleChangeBotMode = async (mode: BotMode) => {
    try {
      await postAction('/bot/mode', { mode });
      showToast(`Modo del copiloto: ${mode}`);
    } catch (err: any) {
      showToast(`Error: ${err.message}`);
    }
  };

  const activeSignal: TradingSignal | undefined = marketData.signals.find((s) => s.symbol === selectedSymbol);

  const demoAutoActive = Boolean(
    marketData.autotrading
    && !marketData.paused
    && !marketData.risk?.locked
    && marketData.strategies?.MOTOR?.stage === 'ENSAYO_DEMO'
    && marketData.strategies?.MOTOR?.can_send
  );

  if (!isLocalPanel && authChecking) {
    return (
      <div className="auth-shell">
        <div className="notice notice-info" style={{ marginBottom: 0 }}>
          <Loader2 size={18} className="animate-spin" /> Verificando sesión…
        </div>
      </div>
    );
  }

  if (!isLocalPanel && !cloudUser) {
    return <AuthView onAuthenticated={(u) => setCloudUser(u)} />;
  }

  const navItems: NavItem[] = isLocalPanel
    ? [
        { id: 'control', label: 'Control', icon: <SlidersHorizontal {...ICON} /> },
        { id: 'mercado', label: 'Mercado', icon: <Activity {...ICON} /> },
        { id: 'analisis', label: 'Análisis', icon: <FlaskConical {...ICON} /> },
      ]
    : [
        { id: 'resumen', label: 'Resumen', icon: <LayoutDashboard {...ICON} /> },
        { id: 'mercado', label: 'Mercado', icon: <Activity {...ICON} /> },
        { id: 'analisis', label: 'Análisis', icon: <FlaskConical {...ICON} /> },
        ...(cloudUser?.role === 'admin' ? [{ id: 'usuarios', label: 'Usuarios', icon: <Users {...ICON} /> }] : []),
      ];

  // Una sola señal de vida en la barra, en lugar de tres chips repitiendo lo mismo
  const status = (() => {
    if (isLocalPanel) {
      if (engineOk) return { cls: 'chip-gain', live: true, text: 'Motor en línea' };
      return engine.state === 'checking'
        ? { cls: '', live: false, text: 'Buscando el motor…' }
        : { cls: 'chip-warn', live: false, text: 'Sin motor' };
    }
    const ts = bot.data?.status?.ts ?? bot.data?.synced_at;
    if (!ts) return null;
    const online = ago(ts).minutes < 20;
    return { cls: online ? 'chip-gain' : 'chip-warn', live: online, text: online ? 'PC en línea' : 'PC sin respuesta' };
  })();

  const banners = (
    <>
      {engine.state === 'waiting' && (
        <div className="notice notice-warn">
          <div>
            <strong>Todavía no llegan datos del PC.</strong>
            <div>Déjalo encendido, con MetaTrader abierto y <span className="num-mono">start_terminal.bat</span> en marcha.</div>
          </div>
        </div>
      )}

      {remote && (
        <div className="notice notice-info">
          <Eye size={18} style={{ flexShrink: 0 }} />
          <div>Señales de tu PC, actualizadas cada pocos segundos. Desde aquí solo se mira: no se envían órdenes.</div>
        </div>
      )}

      {(engine.state === 'offline' || engine.state === 'foreign') && (
        <div className="notice notice-warn">
          <AlertTriangle size={18} style={{ flexShrink: 0 }} />
          <div style={{ flex: 1 }}>
            {engine.state === 'foreign' ? (
              <>
                <strong>En {getApiBase()} responde otra aplicación, no el motor de MT5 Señales.</strong>
                <div>
                  Otro proyecto usa ese puerto. Arranca el motor con <span className="num-mono">start_terminal.bat</span>{' '}
                  (usa el puerto 8765) o cambia la dirección en el engranaje.
                </div>
              </>
            ) : (
              <>
                <strong>No encuentro el motor en {getApiBase()}.</strong>
                <ol>
                  <li>Abre MetaTrader 5 e inicia sesión en tu cuenta.</li>
                  <li>Ejecuta <span className="num-mono">start_terminal.bat</span> en el PC donde está MetaTrader.</li>
                </ol>
              </>
            )}
          </div>
          <div className="notice-actions">
            <button className="btn-ghost" onClick={() => setRetryKey((k) => k + 1)}>
              <RefreshCw size={14} /> Reintentar
            </button>
          </div>
        </div>
      )}

      {engineOk && marketData.verdict && <VerdictBanner verdict={marketData.verdict} />}

      {engine.state === 'locked' && (
        <div className="notice notice-warn">
          <Lock size={18} style={{ flexShrink: 0 }} />
          <div>
            <strong>El motor en {getApiBase()} pide una clave.</strong>
            <div>
              Ábrela con el engranaje y pega la clave de lectura u operar de tu archivo <span className="num-mono">motor.env</span>.
              Sin clave no se muestra nada de la cuenta.
            </div>
          </div>
        </div>
      )}

      {readOnly && !remote && (
        <div className="notice notice-info">
          <Eye size={18} style={{ flexShrink: 0 }} />
          <div style={{ flex: 1 }}>
            <strong>Panel de solo lectura.</strong> Ves precios, señales y posiciones; las órdenes, los cierres y el kill
            switch se manejan desde el panel local.
          </div>
          <div className="notice-actions">
            <a className="btn-ghost" href={engine.localPanel}>Abrir panel local</a>
          </div>
        </div>
      )}

      {/* Sin MT5 no hay precios reales: se avisa antes que cualquier señal */}
      {engineOk && marketData.mt5_connected === false && (
        <div className="notice notice-bad">
          <AlertTriangle size={18} style={{ flexShrink: 0 }} />
          <div>
            <strong>MetaTrader está desconectado: no hay precios reales.</strong>
            <div>
              Las velas son simuladas y no se generan señales ni órdenes. Abre MetaTrader 5 en el PC e inicia sesión; la
              app se reconecta sola en unos segundos.
              {marketData.mt5_status && <> Motivo: {marketData.mt5_status}</>}
            </div>
          </div>
        </div>
      )}

      {marketData.risk?.locked && (
        <div className="notice notice-bad">
          <AlertTriangle size={18} style={{ flexShrink: 0 }} />
          <div style={{ flex: 1 }}>
            <strong>Bloqueo de seguridad activo.</strong>
            <div>{marketData.risk.lock_reason}</div>
          </div>
          {!readOnly && (
            <div className="notice-actions">
              <button className="btn" onClick={handleResetRisk}>Desbloquear</button>
            </div>
          )}
        </div>
      )}
    </>
  );

  const signalsAndCopilot = (
    <div className="stack">
      <BotCopilotPanel
        selectedSignal={activeSignal}
        botMode={marketData.bot_mode}
        botLogs={marketData.bot_logs}
        onChangeMode={handleChangeBotMode}
      />
      <SignalsPanel
        signals={marketData.signals}
        selectedSymbol={selectedSymbol}
        onSelectSymbol={setSelectedSymbol}
        onOrderExecuted={(msg) => showToast(msg)}
        readOnly={readOnly}
        demoAutoActive={demoAutoActive}
      />
    </div>
  );

  let content: React.ReactNode;
  if (!isLocalPanel && cloudUser) {
    if (tab === 'usuarios') {
      content = <AdminUsersView onMessage={showToast} onUnauthorized={dropSession} />;
    } else if (tab === 'analisis') {
      content = <AnalisisCloudView bot={bot} />;
    } else if (tab === 'mercado') {
      content = <>{banners}{signalsAndCopilot}</>;
    } else {
      content = <ResumenView bot={bot} user={cloudUser} onMessage={showToast} />;
    }
  } else if (tab === 'mercado') {
    content = (
      <>
        {banners}
        <div className="terminal-grid">
          <div className="stack">
            <LightweightChart symbol={selectedSymbol} activeSignal={activeSignal} onSelectSymbol={setSelectedSymbol} watchlist={WATCHLIST} />
          </div>
          {signalsAndCopilot}
        </div>
      </>
    );
  } else if (tab === 'analisis') {
    content = (
      <div className="stack">
        {/* key: vuelven a cargar sus datos cuando el motor aparece */}
        <BacktestPanel key={`bt-${engineOk}`} onMessage={showToast} />
        <ForwardPanel key={`fw-${engineOk}`} onMessage={showToast} />
        <JournalPanel key={`jr-${engineOk}`} />
      </div>
    );
  } else {
    content = (
      <>
        <Header
          account={marketData.account}
          risk={marketData.risk}
          autotrading={marketData.autotrading}
          wsConnected={engineOk}
          engineLocked={engine.state === 'locked'}
          mt5Connected={marketData.mt5_connected}
          canTrade={!readOnly}
          onResetRisk={handleResetRisk}
          onToggleAutoTrading={handleToggleAutoTrading}
        />
        {banners}
        <div className="stack">
          <PositionsPanel positions={marketData.positions} onPositionClosed={showToast} readOnly={readOnly} />
          <StrategiesPanel strategies={marketData.strategies} readOnly={readOnly} onMessage={showToast} />
        </div>
      </>
    );
  }

  return (
    <AppShell
      tabs={navItems}
      current={tab}
      onChange={chooseTab}
      wide={tab === 'mercado' && isLocalPanel}
      user={!isLocalPanel ? cloudUser : null}
      onLogout={handleLogout}
      status={status && (
        <span className={`chip ${status.cls}`}>
          <span className={`dot ${status.live ? 'dot-live' : ''}`} aria-hidden />
          {status.text}
        </span>
      )}
    >
      {content}
      {toastMessage && (
        <div className="toast" role="status">
          <Info size={16} style={{ flexShrink: 0, color: 'var(--brass)' }} />
          <span>{toastMessage}</span>
        </div>
      )}
    </AppShell>
  );
};

export default App;
