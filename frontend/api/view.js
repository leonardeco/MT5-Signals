import { get, put } from '@vercel/blob';
import { isMotor, resolveUser } from './_lib.js';

const PATH = 'mt5-market.json';
const MAX_BYTES = 500_000;

export default async function handler(req, res) {
  if (req.method === 'GET') {
    const user = await resolveUser(req);
    if (!user) {
      res.status(401).json({ detail: 'Inicia sesión para continuar' });
      return;
    }
    try {
      const result = await get(PATH, { access: 'private', useCache: false });
      if (!result?.stream) {
        res.status(404).json({ detail: 'Aún no hay lectura del PC' });
        return;
      }
      const text = await new Response(result.stream).text();
      res.setHeader('Cache-Control', 'no-store');
      res.status(200).json(JSON.parse(text));
    } catch (err) {
      const missing = err?.statusCode === 404 || String(err?.message || '').includes('404');
      res.status(missing ? 404 : 502).json({
        detail: missing ? 'Aún no hay lectura del PC' : 'No se pudo leer la vista',
      });
    }
    return;
  }

  if (req.method === 'POST') {
    // Solo el motor (MT5_SYNC_TOKEN) puede escribir; la clave del celular (VIEW_TOKEN) es estrictamente de lectura
    if (!isMotor(req)) {
      res.status(401).json({ detail: 'Clave del motor incorrecta' });
      return;
    }
    const body = typeof req.body === 'string'
      ? req.body
      : Buffer.isBuffer(req.body)
        ? req.body.toString('utf8')
        : JSON.stringify(req.body ?? {});
    if (body.length > MAX_BYTES) {
      res.status(413).json({ detail: 'Lectura demasiado grande' });
      return;
    }
    await put(PATH, body, {
      access: 'private',
      addRandomSuffix: false,
      allowOverwrite: true,
      contentType: 'application/json',
      cacheControlMaxAge: 0,
    });
    res.status(204).end();
    return;
  }

  res.status(405).json({ detail: 'Método no permitido' });
}
