// /api/users — gestión de correos y permisos (exclusivo para el administrador leonardecojt@gmail.com).
import {
  ADMIN_EMAIL,
  db,
  ensureSchema,
  hashPassword,
  normalizeEmail,
  readJson,
  resolveUser,
  validEmail,
} from './_lib.js';

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store');
  const sql = db();
  await ensureSchema(sql);

  const actor = await resolveUser(req, sql);
  if (!actor) return res.status(401).json({ detail: 'Inicia sesión para continuar' });
  if (actor.role !== 'admin') {
    return res.status(403).json({ detail: 'Acceso exclusivo para el administrador' });
  }

  if (req.method === 'GET') {
    const users = await sql`
      SELECT id, email, name, (password_hash IS NOT NULL) AS has_password, role, active, created_at, last_login_at
      FROM app_users
      ORDER BY (email = ${ADMIN_EMAIL}) DESC, created_at DESC`;
    const [cfg] = await sql`SELECT value FROM app_config WHERE key = 'registration_mode'`;
    return res.status(200).json({
      users: users.map((u) => ({
        id: Number(u.id),
        email: u.email,
        name: u.name || '',
        has_password: Boolean(u.has_password),
        role: u.email === ADMIN_EMAIL ? 'admin' : u.role,
        active: u.email === ADMIN_EMAIL ? true : Boolean(u.active),
        created_at: u.created_at,
        last_login_at: u.last_login_at,
      })),
      registration_mode: cfg?.value === 'closed' ? 'closed' : 'open',
      admin_email: ADMIN_EMAIL,
    });
  }

  if (req.method === 'POST') {
    let body;
    try {
      body = readJson(req);
    } catch {
      return res.status(400).json({ detail: 'JSON inválido' });
    }

    if (body.action === 'registration_mode') {
      const mode = body.mode === 'closed' ? 'closed' : 'open';
      await sql`
        INSERT INTO app_config (key, value) VALUES ('registration_mode', ${mode})
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value`;
      return res.status(200).json({ registration_mode: mode });
    }

    const email = normalizeEmail(body.email);
    if (!validEmail(email)) {
      return res.status(400).json({ detail: 'Escribe un correo electrónico válido' });
    }
    const isMainAdmin = email === ADMIN_EMAIL;
    const role = isMainAdmin ? 'admin' : (body.role === 'admin' ? 'admin' : 'viewer');
    const active = isMainAdmin ? true : (body.active !== false);
    const nameProvided = typeof body.name === 'string';
    const name = String(body.name || '').trim().slice(0, 80);
    const rawPassword = String(body.password || '');
    if (rawPassword && rawPassword.length < 6) {
      return res.status(400).json({ detail: 'La contraseña debe tener al menos 6 caracteres' });
    }
    const pwdHash = rawPassword ? hashPassword(rawPassword) : null;

    const [saved] = await sql`
      INSERT INTO app_users (email, name, password_hash, role, active)
      VALUES (${email}, ${name}, ${pwdHash}, ${role}, ${active})
      ON CONFLICT (email) DO UPDATE SET
        name = CASE WHEN ${nameProvided} AND ${name} <> '' THEN ${name} ELSE app_users.name END,
        password_hash = COALESCE(${pwdHash}, app_users.password_hash),
        role = ${role},
        active = ${active}
      RETURNING id, email, name, (password_hash IS NOT NULL) AS has_password, role, active, created_at, last_login_at`;

    if (!active) {
      await sql`DELETE FROM app_sessions WHERE user_id = ${saved.id}`;
    }

    return res.status(200).json({
      user: {
        id: Number(saved.id),
        email: saved.email,
        name: saved.name || '',
        has_password: Boolean(saved.has_password),
        role: saved.role,
        active: Boolean(saved.active),
        created_at: saved.created_at,
        last_login_at: saved.last_login_at,
      },
    });
  }

  if (req.method === 'DELETE') {
    const url = new URL(req.url, 'http://x');
    const idParam = Number(url.searchParams.get('id') || 0);
    const emailParam = normalizeEmail(url.searchParams.get('email'));

    const [target] = idParam
      ? await sql`SELECT id, email FROM app_users WHERE id = ${idParam}`
      : await sql`SELECT id, email FROM app_users WHERE email = ${emailParam}`;

    if (!target) return res.status(404).json({ detail: 'Usuario no encontrado' });
    if (target.email === ADMIN_EMAIL || Number(target.id) === actor.id) {
      return res.status(400).json({ detail: 'No puedes eliminar la cuenta principal del administrador' });
    }

    await sql`DELETE FROM app_users WHERE id = ${target.id}`;
    return res.status(200).json({ deleted: target.email });
  }

  return res.status(405).json({ detail: 'Método no permitido' });
}
