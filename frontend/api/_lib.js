// Piezas comunes de las funciones de la nube (fase 8). Los archivos que empiezan por _ no son rutas en Vercel.
//
// - La base de datos (Neon, plan gratis) es una COPIA para ver el bot: la fuente de verdad es el SQLite del PC.
// - Dos claves distintas:
//     MT5_SYNC_TOKEN  la usa solo el motor para escribir historial;
//     VIEW_TOKEN      la del celular: leer y pedir pausar/reanudar, nada más.
import crypto from 'node:crypto';
import { neon } from '@neondatabase/serverless';

export function bearer(req) {
  const raw = req.headers.authorization || req.headers.Authorization || '';
  return raw.startsWith('Bearer ') ? raw.slice('Bearer '.length).trim() : '';
}

export function sameSecret(given, expected) {
  if (!given || !expected) return false;
  const a = Buffer.from(given);
  const b = Buffer.from(expected);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

export function isMotor(req) {
  return sameSecret(bearer(req), (process.env.MT5_SYNC_TOKEN || '').trim());
}

export function isViewer(req) {
  return sameSecret(bearer(req), (process.env.VIEW_TOKEN || '').trim());
}

let sqlClient = null;
export function db() {
  // Inicialización perezosa: sin DATABASE_URL (p. ej. en un build) no se rompe al importar
  if (!sqlClient) sqlClient = neon(process.env.DATABASE_URL);
  return sqlClient;
}

let schemaReady = false;
export async function ensureSchema(sql = db()) {
  if (schemaReady) return;
  await sql`CREATE TABLE IF NOT EXISTS bot_status (
    id integer PRIMARY KEY DEFAULT 1, data jsonb NOT NULL, updated_at timestamptz NOT NULL DEFAULT now())`;
  await sql`CREATE TABLE IF NOT EXISTS trades (
    ticket bigint PRIMARY KEY, symbol text, direction text, strategy text, leg text, group_id bigint,
    volume double precision, entry_price double precision, close_price double precision, sl double precision,
    tp double precision, status text, profit double precision, r_multiple double precision,
    open_time timestamptz, close_time timestamptz, updated_at timestamptz NOT NULL DEFAULT now())`;
  await sql`CREATE TABLE IF NOT EXISTS events (
    id bigserial PRIMARY KEY, ts timestamptz NOT NULL, text text NOT NULL, UNIQUE (ts, text))`;
  await sql`CREATE TABLE IF NOT EXISTS equity_samples (
    ts timestamptz PRIMARY KEY, balance double precision NOT NULL, equity double precision NOT NULL)`;
  await sql`CREATE TABLE IF NOT EXISTS forward_reports (generated timestamptz PRIMARY KEY, data jsonb NOT NULL)`;
  schemaReady = true;
}

export function readJson(req) {
  if (req.body && typeof req.body === 'object' && !Buffer.isBuffer(req.body)) return req.body;
  const text = Buffer.isBuffer(req.body) ? req.body.toString('utf8') : String(req.body || '{}');
  return JSON.parse(text || '{}');
}

export const COMMAND_PATH = 'mt5-command.json';
export const ALLOWED_COMMANDS = ['pausar', 'reanudar'];
