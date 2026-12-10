// Piezas comunes de las funciones de la nube (fase 8 + cuentas de usuario y panel administrador).
// Los archivos que empiezan por _ no son rutas en Vercel.
//
// - La base de datos (Neon, plan gratis) guarda la copia del bot y las cuentas de acceso a la web.
// - Separación de permisos:
//     MT5_SYNC_TOKEN  la usa solo el motor del PC para escribir estado/operaciones;
//     Sesión de usuario (app_sessions) o VIEW_TOKEN:
//       · viewer: ver la cuenta demo, señales, curva y estrategias (solo lectura);
//       · admin (leonardecojt@gmail.com): además puede pausar/reanudar el bot y gestionar usuarios (agregar/eliminar correos).
import crypto from 'node:crypto';
import { neon } from '@neondatabase/serverless';

export const ADMIN_EMAIL = (process.env.ADMIN_EMAIL || 'leonardecojt@gmail.com').trim().toLowerCase();
export const SESSION_DAYS = 30;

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

export function normalizeEmail(raw) {
  return String(raw || '').trim().toLowerCase();
}

export function validEmail(email) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) && email.length <= 160;
}

export function hashPassword(password) {
  const salt = crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(String(password), salt, 64).toString('hex');
  return `scrypt:${salt}:${derived}`;
}

export function verifyPassword(password, stored) {
  if (!stored || typeof stored !== 'string' || !stored.startsWith('scrypt:')) return false;
  const parts = stored.split(':');
  if (parts.length !== 3 || !parts[1] || !parts[2]) return false;
  const derived = crypto.scryptSync(String(password), parts[1], 64);
  const expected = Buffer.from(parts[2], 'hex');
  return derived.length === expected.length && crypto.timingSafeEqual(derived, expected);
}

export function createSessionToken() {
  return crypto.randomBytes(32).toString('base64url');
}

export function hashToken(token) {
  return crypto.createHash('sha256').update(String(token || '')).digest('hex');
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
  await sql`CREATE TABLE IF NOT EXISTS app_users (
    id bigserial PRIMARY KEY,
    email text UNIQUE NOT NULL,
    name text NOT NULL DEFAULT '',
    password_hash text,
    role text NOT NULL DEFAULT 'viewer',
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz)`;
  await sql`CREATE TABLE IF NOT EXISTS app_sessions (
    token_hash text PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES app_users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now())`;
  await sql`CREATE TABLE IF NOT EXISTS app_config (
    key text PRIMARY KEY,
    value text NOT NULL)`;
  schemaReady = true;
}

export async function resolveUser(req, sql = null) {
  const tok = bearer(req);
  if (!tok) return null;
  if (isViewer(req)) {
    return { id: 0, email: ADMIN_EMAIL, name: 'Administrador', role: 'admin', via: 'view_token' };
  }
  const client = sql || db();
  await ensureSchema(client);
  const th = hashToken(tok);
  const [row] = await client`
    SELECT u.id, u.email, u.name, u.role, u.active
    FROM app_sessions s
    JOIN app_users u ON u.id = s.user_id
    WHERE s.token_hash = ${th} AND s.expires_at > now()`;
  if (!row || !row.active) return null;
  const role = row.email === ADMIN_EMAIL ? 'admin' : row.role;
  return { id: Number(row.id), email: row.email, name: row.name || '', role };
}

export function readJson(req) {
  if (req.body && typeof req.body === 'object' && !Buffer.isBuffer(req.body)) return req.body;
  const text = Buffer.isBuffer(req.body) ? req.body.toString('utf8') : String(req.body || '{}');
  return JSON.parse(text || '{}');
}

export const COMMAND_PATH = 'mt5-command.json';
export const ALLOWED_COMMANDS = ['pausar', 'reanudar'];
