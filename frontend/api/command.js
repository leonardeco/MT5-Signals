// /api/command — pausar o reanudar el bot desde la web (exclusivo para el administrador).
//
// POST (admin)           {"action": "pausar" | "reanudar"} deja la orden pendiente en Vercel Blob.
// GET  (MT5_SYNC_TOKEN)  el motor la consulta cada minuto (en Blob, sin despertar Neon); DELETE la da por aplicada.
import { del, get, put } from '@vercel/blob';
import { ALLOWED_COMMANDS, COMMAND_PATH, isMotor, readJson, resolveUser } from './_lib.js';

async function pending() {
  try {
    const result = await get(COMMAND_PATH, { access: 'private', useCache: false });
    if (!result?.stream) return null;
    return JSON.parse(await new Response(result.stream).text());
  } catch (err) {
    if (err?.statusCode === 404 || String(err?.message || '').includes('404')) return null;
    throw err;
  }
}

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store');

  if (req.method === 'POST') {
    const user = await resolveUser(req);
    if (!user) return res.status(401).json({ detail: 'Inicia sesión para continuar' });
    if (user.role !== 'admin') {
      return res.status(403).json({ detail: 'Solo el administrador puede pausar o reanudar el bot' });
    }
    let action;
    try {
      action = String(readJson(req).action || '');
    } catch {
      return res.status(400).json({ detail: 'JSON inválido' });
    }
    if (!ALLOWED_COMMANDS.includes(action)) {
      return res.status(400).json({ detail: 'Solo se puede pausar o reanudar: desde la web no se opera' });
    }
    const command = { id: Date.now(), action, created_at: new Date().toISOString() };
    await put(COMMAND_PATH, JSON.stringify(command), {
      access: 'private', addRandomSuffix: false, allowOverwrite: true, contentType: 'application/json',
      cacheControlMaxAge: 0,
    });
    return res.status(202).json({ pending: command, detail: 'El PC la aplicará en menos de un minuto si está encendido' });
  }

  if (req.method === 'GET') {
    if (isMotor(req)) {
      const command = await pending();
      return command ? res.status(200).json(command) : res.status(204).end();
    }
    const user = await resolveUser(req);
    if (!user) return res.status(401).json({ detail: 'Inicia sesión para continuar' });
    return res.status(200).json({ pending: user.role === 'admin' ? await pending() : null });
  }

  if (req.method === 'DELETE') {
    if (!isMotor(req)) return res.status(401).json({ detail: 'Clave del motor incorrecta' });
    // Solo borra la orden que el motor aplicó: una más nueva que llegó entretanto se conserva
    const applied = Number(new URL(req.url, 'http://x').searchParams.get('id'));
    const current = await pending();
    if (current && current.id === applied) await del(COMMAND_PATH).catch(() => {});
    return res.status(204).end();
  }

  return res.status(405).json({ detail: 'Método no permitido' });
}
