// /api/auth — registro, inicio de sesión, consulta de sesión actual y cierre de sesión.
// leonardecojt@gmail.com (ADMIN_EMAIL) recibe siempre el rol 'admin'.
import {
  ADMIN_EMAIL,
  SESSION_DAYS,
  bearer,
  createSessionToken,
  db,
  ensureSchema,
  hashPassword,
  hashToken,
  normalizeEmail,
  readJson,
  resolveUser,
  validEmail,
  verifyPassword,
} from './_lib.js';

async function issueSession(sql, userId) {
  const token = createSessionToken();
  const tokenHash = hashToken(token);
  await sql`DELETE FROM app_sessions WHERE expires_at <= now()`;
  await sql`INSERT INTO app_sessions (token_hash, user_id, expires_at)
            VALUES (${tokenHash}, ${userId}, now() + (${SESSION_DAYS} * interval '1 day'))`;
  return token;
}

async function getRegistrationMode(sql) {
  const [row] = await sql`SELECT value FROM app_config WHERE key = 'registration_mode'`;
  return row?.value === 'closed' ? 'closed' : 'open';
}

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store');
  const sql = db();
  await ensureSchema(sql);

  if (req.method === 'GET') {
    const user = await resolveUser(req, sql);
    if (!user) return res.status(401).json({ detail: 'Sesión no iniciada o expirada' });
    return res.status(200).json({ user, admin_email: ADMIN_EMAIL });
  }

  if (req.method !== 'POST') {
    return res.status(405).json({ detail: 'Método no permitido' });
  }

  let body;
  try {
    body = readJson(req);
  } catch {
    return res.status(400).json({ detail: 'JSON inválido' });
  }

  const action = String(body.action || '').trim().toLowerCase();

  if (action === 'logout') {
    const tok = bearer(req);
    if (tok) {
      await sql`DELETE FROM app_sessions WHERE token_hash = ${hashToken(tok)}`;
    }
    return res.status(200).json({ ok: true });
  }

  const email = normalizeEmail(body.email);
  const password = String(body.password || '');

  if (!validEmail(email)) {
    return res.status(400).json({ detail: 'Escribe un correo electrónico válido' });
  }

  if (action === 'register') {
    if (password.length < 6) {
      return res.status(400).json({ detail: 'La contraseña debe tener al menos 6 caracteres' });
    }
    const name = String(body.name || '').trim().slice(0, 80);
    const isAdmin = email === ADMIN_EMAIL;
    const [existing] = await sql`SELECT * FROM app_users WHERE email = ${email}`;

    if (existing) {
      if (!existing.active && !isAdmin) {
        return res.status(403).json({ detail: 'Este correo está desactivado por el administrador' });
      }
      if (existing.password_hash) {
        return res.status(409).json({ detail: 'Ya existe una cuenta con este correo. Entra en «Iniciar sesión».' });
      }
      // Correo pre-autorizado por el administrador sin contraseña definida aún
      const role = isAdmin ? 'admin' : existing.role;
      const pwdHash = hashPassword(password);
      const [updated] = await sql`
        UPDATE app_users
        SET password_hash = ${pwdHash},
            name = CASE WHEN ${name} <> '' THEN ${name} ELSE name END,
            role = ${role},
            active = true,
            last_login_at = now()
        WHERE id = ${existing.id}
        RETURNING id, email, name, role`;
      const token = await issueSession(sql, updated.id);
      return res.status(200).json({
        token,
        user: { id: Number(updated.id), email: updated.email, name: updated.name, role: updated.role },
      });
    }

    const regMode = await getRegistrationMode(sql);
    if (regMode === 'closed' && !isAdmin) {
      return res.status(403).json({
        detail: 'El registro libre está cerrado. Pide al administrador que agregue tu correo.',
      });
    }

    const role = isAdmin ? 'admin' : 'viewer';
    const pwdHash = hashPassword(password);
    const [created] = await sql`
      INSERT INTO app_users (email, name, password_hash, role, active, last_login_at)
      VALUES (${email}, ${name}, ${pwdHash}, ${role}, true, now())
      RETURNING id, email, name, role`;
    const token = await issueSession(sql, created.id);
    return res.status(201).json({
      token,
      user: { id: Number(created.id), email: created.email, name: created.name, role: created.role },
    });
  }

  if (action === 'login') {
    const [row] = await sql`SELECT * FROM app_users WHERE email = ${email}`;
    if (!row) {
      return res.status(401).json({ detail: 'Correo o contraseña incorrectos' });
    }
    if (!row.active && email !== ADMIN_EMAIL) {
      return res.status(403).json({ detail: 'Tu acceso fue bloqueado por el administrador' });
    }
    if (!row.password_hash) {
      return res.status(400).json({
        detail: 'Tu correo ya está autorizado: usa la pestaña «Crear cuenta» para definir tu contraseña.',
      });
    }
    if (!verifyPassword(password, row.password_hash)) {
      return res.status(401).json({ detail: 'Correo o contraseña incorrectos' });
    }
    const role = email === ADMIN_EMAIL ? 'admin' : row.role;
    await sql`UPDATE app_users SET role = ${role}, active = true, last_login_at = now() WHERE id = ${row.id}`;
    const token = await issueSession(sql, row.id);
    return res.status(200).json({
      token,
      user: { id: Number(row.id), email: row.email, name: row.name || '', role },
    });
  }

  return res.status(400).json({ detail: 'Acción desconocida (usa login, register o logout)' });
}
