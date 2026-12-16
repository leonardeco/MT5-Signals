import { useCallback, useEffect, useState } from 'react';
import { getViewToken } from '../api';
import type { CloudUser } from '../api';

// Datos de la copia en la nube (Neon vía /api/bot). Funcionan aunque el PC esté apagado: son lo último que el motor
// sincronizó. Solo el administrador puede pausar o reanudar (la nube lo reenvía al PC en menos de un minuto).

export interface CloudPosition {
  symbol: string; type: string; volume: number; price_open: number; price_current?: number;
  sl: number; tp: number; profit: number; is_breakeven?: boolean;
}
export interface CloudStrategy {
  name: string; stage: string; can_send: boolean; send_reason: string;
  live?: { n: number; avg_r: number | null }; expected_r?: number;
  symbols?: Record<string, { estado: string; periodo?: string | null; sesiones_para_rebalanceo?: number | null }>;
}
export interface CloudStatus {
  ts: string; mt5_connected: boolean; autotrading: boolean; paused: boolean; guardian?: boolean | null;
  verdict?: string | null;
  account: { balance?: number; equity?: number; profit?: number };
  risk: { daily_pnl_pct?: number; max_daily_loss_pct?: number; locked?: boolean; lock_reason?: string };
  cuenta: { login?: number; demo?: boolean; hedging?: boolean; algo_trading?: boolean };
  positions: CloudPosition[];
  signals?: { symbol: string; direction: string; state?: string; score?: number }[];
  strategies: Record<string, CloudStrategy>;
}
export interface CloudTrade {
  ticket: number; symbol: string; direction: string; strategy: string; leg?: string; group_id?: number | null;
  status: string; profit?: number | null; r_multiple?: number | null; volume?: number | null;
  open_time?: string; close_time?: string | null;
}
export interface EquityPoint { t: string; balance: number; equity: number }
export interface StrategyStats { n: number; avg_r: number | null; win_rate: number | null; total_r: number }
export interface ForwardRow { n: number; avg_r?: number | null; t_stat?: number | null }
export interface BotResponse {
  status: CloudStatus | null;
  synced_at: string | null;
  trades: CloudTrade[];
  stats: Record<string, StrategyStats>;
  events: { ts: string; text: string }[];
  forward: { MOTOR?: ForwardRow; 'H-B'?: ForwardRow } | null;
  equity?: EquityPoint[];
}

export interface CloudBot {
  data: BotResponse | null;
  error: string | null;
  loading: boolean;
  pending: string | null;
  reload: () => void;
  send: (action: 'pausar' | 'reanudar') => Promise<string>;
}

export function useCloudBot(user: CloudUser | null, onUnauthorized: () => void): CloudBot {
  const isAdmin = user?.role === 'admin';
  const [data, setData] = useState<BotResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [pending, setPending] = useState<string | null>(null);

  const load = useCallback(async () => {
    const token = getViewToken();
    if (!token) return onUnauthorized();
    setLoading(true);
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const [botRes, cmdRes] = await Promise.all([
        fetch('/api/bot', { cache: 'no-store', headers }),
        isAdmin ? fetch('/api/command', { cache: 'no-store', headers }) : Promise.resolve(null),
      ]);
      if (botRes.status === 401) return onUnauthorized();
      if (!botRes.ok) throw new Error(`HTTP ${botRes.status}`);
      setData(await botRes.json());
      const cmd = cmdRes && cmdRes.ok ? await cmdRes.json() : null;
      setPending(cmd?.pending?.action ?? null);
      setError(null);
    } catch (err) {
      setError(`No se pudo leer la nube: ${(err as Error).message}`);
    } finally {
      setLoading(false);
    }
  }, [isAdmin, onUnauthorized]);

  useEffect(() => {
    if (!user) return;
    const first = setTimeout(load, 0);
    const id = setInterval(load, 30_000);
    return () => { clearTimeout(first); clearInterval(id); };
  }, [user, load]);

  const send = useCallback(async (action: 'pausar' | 'reanudar') => {
    const res = await fetch('/api/command', {
      method: 'POST',
      headers: { Authorization: `Bearer ${getViewToken()}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ action }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail ?? `Error ${res.status}`);
    setPending(action);
    return String(body.detail ?? 'Orden enviada');
  }, []);

  return { data, error, loading, pending, reload: load, send };
}
