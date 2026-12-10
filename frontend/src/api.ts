import type { MarketUpdate } from './types';

export const DEFAULT_API_BASE = 'http://127.0.0.1:8765';
export const LOCAL_PANEL_URL = 'http://localhost:5180';
export const SERVICE_ID = 'mt5-senales';
const STORAGE_KEY = 'mt5quant.apiBase';
const VIEW_TOKEN_KEY = 'mt5quant.viewToken';
const TOKEN_KEY = 'mt5quant.token';

// Clave del motor (solo cuando el motor está en un VPS). Se guarda únicamente en este navegador.
export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY)?.trim() ?? '';
  } catch {
    return '';
  }
}

export function setToken(token: string) {
  try {
    if (token.trim()) localStorage.setItem(TOKEN_KEY, token.trim());
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* sin almacenamiento el panel funciona sin clave */
  }
}

export function getApiBase(): string {
  const fromEnv = (import.meta.env.VITE_API_BASE as string | undefined)?.trim() ?? '';
  let stored = '';
  try {
    stored = localStorage.getItem(STORAGE_KEY)?.trim() ?? '';
  } catch {
    stored = '';
  }
  return (stored || fromEnv || DEFAULT_API_BASE).replace(/\/$/, '');
}

export function setApiBase(url: string) {
  const clean = url.trim().replace(/\/$/, '');
  try {
    if (!clean || clean === DEFAULT_API_BASE) localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, clean);
  } catch {
    /* el panel sigue con el valor por defecto */
  }
}

export function apiUrl(path: string): string {
  return `${getApiBase()}${path.startsWith('/') ? path : `/${path}`}`;
}

export function wsUrl(path: string): string {
  const http = apiUrl(path);
  if (http.startsWith('https://')) return `wss://${http.slice('https://'.length)}`;
  if (http.startsWith('http://')) return `ws://${http.slice('http://'.length)}`;
  return http;
}

export function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const token = getToken();
  if (!token) return fetch(apiUrl(path), init);
  const headers = new Headers(init?.headers);
  headers.set('Authorization', `Bearer ${token}`);
  return fetch(apiUrl(path), { ...init, headers });
}

export function getViewToken(): string {
  try {
    return localStorage.getItem(VIEW_TOKEN_KEY)?.trim() ?? '';
  } catch {
    return '';
  }
}

/**
 * Enlace de acceso (mt5-signals.vercel.app/#clave=…), que llega por Telegram: guarda la clave en este navegador y la
 * borra de la barra de direcciones. Va tras el «#», así que nunca viaja al servidor ni queda en registros.
 */
export function takeKeyFromLink(): boolean {
  const hash = window.location.hash.replace(/^#/, '');
  if (!hash) return false;
  const key = new URLSearchParams(hash).get('clave')?.trim();
  if (!key) return false;
  setViewToken(key);
  window.history.replaceState(null, '', window.location.pathname + window.location.search);
  return true;
}

export function setViewToken(token: string) {
  const clean = token.trim();
  try {
    if (!clean) localStorage.removeItem(VIEW_TOKEN_KEY);
    else localStorage.setItem(VIEW_TOKEN_KEY, clean);
  } catch {
    /* el celular vuelve a pedir la clave */
  }
}


// El navegador no deja poner cabeceras en un WebSocket: la clave va como subprotocolo, nunca en la URL
export function openSocket(path: string): WebSocket {
  const token = getToken();
  return token ? new WebSocket(wsUrl(path), ['bearer', token]) : new WebSocket(wsUrl(path));
}

// 'locked': el motor responde pero pide su clave (VPS).
// 'remote' | 'needs-key' | 'waiting': vista del celular a través de /api/view (Vercel).
export type EngineState = 'checking' | 'ok' | 'offline' | 'foreign' | 'locked' | 'remote' | 'needs-key' | 'waiting';

export interface EngineStatus {
  state: EngineState;
  canTrade: boolean;
  version?: string;
  localPanel: string;
}

export async function checkEngine(): Promise<EngineStatus> {
  const base: EngineStatus = { state: 'offline', canTrade: false, localPanel: LOCAL_PANEL_URL };
  let res: Response;
  try {
    res = await apiFetch('/status', { cache: 'no-store' });
  } catch {
    return base;
  }
  try {
    const body = await res.json();
    if (!res.ok || body?.service !== SERVICE_ID) return { ...base, state: 'foreign' };
    if (body.auth_required && !body.authenticated) return { ...base, state: 'locked', version: body.version };
    return {
      state: 'ok',
      canTrade: Boolean(body.can_trade),
      version: body.version,
      localPanel: body.local_panel || LOCAL_PANEL_URL,
    };
  } catch {
    return { ...base, state: 'foreign' };
  }
}

export interface CloudUser {
  id: number;
  email: string;
  name: string;
  role: 'admin' | 'viewer';
}

export async function fetchSessionUser(): Promise<CloudUser | null> {
  const token = getViewToken();
  if (!token) return null;
  try {
    const res = await fetch('/api/auth', {
      cache: 'no-store',
      headers: { Authorization: `Bearer ${token}` },
    });
    if (res.status === 401) {
      setViewToken('');
      return null;
    }
    if (!res.ok) return null;
    const body = await res.json();
    return body?.user ?? null;
  } catch {
    return null;
  }
}

export async function logoutSession(): Promise<void> {
  const token = getViewToken();
  setViewToken('');
  if (!token) return;
  try {
    await fetch('/api/auth', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'logout' }),
    });
  } catch {
    /* sesión limpiada localmente */
  }
}

export type RemoteView =
  | { kind: 'market'; market: MarketUpdate }
  | { kind: 'needs-key' }
  | { kind: 'waiting' }
  | { kind: 'unavailable' };

export async function fetchRemoteMarket(): Promise<RemoteView> {
  const token = getViewToken();
  if (!token) return { kind: 'needs-key' };
  try {
    const res = await fetch('/api/view', {
      cache: 'no-store',
      headers: { Authorization: `Bearer ${token}` },
    });
    if (res.status === 401) {
      setViewToken('');
      return { kind: 'needs-key' };
    }
    if (res.status === 404) return { kind: 'waiting' };
    if (!res.ok) return { kind: 'unavailable' };
    const body = await res.json();
    if (body?.type !== 'MARKET_UPDATE') return { kind: 'unavailable' };
    return { kind: 'market', market: body };
  } catch {
    return { kind: 'unavailable' };
  }
}
