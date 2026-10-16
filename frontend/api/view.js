import crypto from 'node:crypto';
import { get, put } from '@vercel/blob';

const PATH = 'mt5-market.json';
const MAX_BYTES = 500_000;

function presented(req) {
  const raw = req.headers.authorization || req.headers.Authorization || '';
  return raw.startsWith('Bearer ') ? raw.slice('Bearer '.length).trim() : '';
}

function authorized(req) {
  const expected = (process.env.VIEW_TOKEN || '').trim();
  const got = presented(req);
  if (!expected || !got) return false;
  const a = Buffer.from(got);
  const b = Buffer.from(expected);
  if (a.length !== b.length) return false;
  return crypto.timingSafeEqual(a, b);
}

export default async function handler(req, res) {
  if (!authorized(req)) {
    res.status(401).json({ detail: 'Clave incorrecta' });
    return;
  }

  if (req.method === 'GET') {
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
