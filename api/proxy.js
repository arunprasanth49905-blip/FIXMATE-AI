/**
 * Vercel Serverless same-origin proxy for /api/v1/* -> RENDER_API_URL/api/v1/*.
 * Keeps auth cookies first-party on the Vercel origin without open-proxy risk.
 */

const HOP_BY_HOP_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
  'host',
  'content-length',
]);

export function resolveBackendOrigin(rawUrl) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) {
    return null;
  }
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
      return null;
    }
    return parsed.origin;
  } catch {
    return null;
  }
}

export function sanitizeApiSubpath(rawPath) {
  const joined = Array.isArray(rawPath) ? rawPath.join('/') : String(rawPath || '');
  const trimmed = joined.replace(/^\/+/, '');
  if (!trimmed || trimmed.includes('..') || trimmed.includes('://') || trimmed.includes('\\')) {
    return null;
  }
  return trimmed;
}

export function rewriteSetCookieForProxy(rawCookie, isHttps = true) {
  let updated = String(rawCookie)
    .replace(/;\s*Domain=[^;]*/gi, '')
    .replace(/;\s*SameSite=None/gi, '; SameSite=Lax');
  if (!isHttps) {
    updated = updated.replace(/;\s*Secure/gi, '');
  }
  return updated;
}

async function readRequestBody(req) {
  if (req.body !== undefined && req.body !== null) {
    if (Buffer.isBuffer(req.body)) return req.body;
    if (typeof req.body === 'string') return Buffer.from(req.body, 'utf-8');
    return Buffer.from(JSON.stringify(req.body), 'utf-8');
  }
  const chunks = [];
  for await (const chunk of req) {
    chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
  }
  return chunks.length > 0 ? Buffer.concat(chunks) : undefined;
}

export function createProxyHandler(fetchImpl = fetch) {
  return async function handler(req, res) {
    const backendOrigin = resolveBackendOrigin(process.env.RENDER_API_URL);
    if (!backendOrigin) {
      res.status(503).json({
        success: false,
        error: {
          code: 'PROXY_NOT_CONFIGURED',
          message: 'Backend proxy target RENDER_API_URL is not configured.',
        },
      });
      return;
    }

    const subpath = sanitizeApiSubpath(req.query?.path);
    if (!subpath) {
      res.status(400).json({
        success: false,
        error: {
          code: 'INVALID_PROXY_PATH',
          message: 'Invalid API proxy path.',
        },
      });
      return;
    }

    const searchParams = new URLSearchParams();
    for (const [k, v] of Object.entries(req.query || {})) {
      if (k === 'path') continue;
      if (Array.isArray(v)) {
        for (const item of v) searchParams.append(k, String(item));
      } else if (v !== undefined) {
        searchParams.append(k, String(v));
      }
    }
    const qs = searchParams.toString();
    const targetUrl = `${backendOrigin}/api/v1/${subpath}${qs ? `?${qs}` : ''}`;

    const forwardHeaders = {};
    for (const [key, val] of Object.entries(req.headers || {})) {
      const lower = key.toLowerCase();
      if (HOP_BY_HOP_HEADERS.has(lower) || val === undefined) continue;
      forwardHeaders[key] = Array.isArray(val) ? val.join(', ') : String(val);
    }

    const method = String(req.method || 'GET').toUpperCase();
    const body =
      method === 'GET' || method === 'HEAD' ? undefined : await readRequestBody(req);

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 55000);

    try {
      const upstream = await fetchImpl(targetUrl, {
        method,
        headers: forwardHeaders,
        body,
        redirect: 'manual',
        signal: controller.signal,
      });

      const isHttps =
        String(req.headers?.['x-forwarded-proto'] || 'https').toLowerCase() === 'https';

      if (typeof upstream.headers.getSetCookie === 'function') {
        const cookies = upstream.headers.getSetCookie();
        if (cookies.length > 0) {
          res.setHeader(
            'Set-Cookie',
            cookies.map((c) => rewriteSetCookieForProxy(c, isHttps))
          );
        }
      } else {
        const singleCookie = upstream.headers.get('set-cookie');
        if (singleCookie) {
          res.setHeader('Set-Cookie', rewriteSetCookieForProxy(singleCookie, isHttps));
        }
      }

      const contentType = upstream.headers.get('content-type');
      if (contentType) res.setHeader('Content-Type', contentType);

      const csrfHeader = upstream.headers.get('x-csrf-token');
      if (csrfHeader) res.setHeader('X-CSRF-Token', csrfHeader);

      const buf = Buffer.from(await upstream.arrayBuffer());
      res.status(upstream.status).send(buf);
    } catch (err) {
      const isTimeout = err && err.name === 'AbortError';
      if (isTimeout) {
        res.setHeader('Retry-After', '5');
      }
      res.status(isTimeout ? 504 : 502).json({
        success: false,
        error: {
          code: isTimeout ? 'BACKEND_TIMEOUT' : 'BACKEND_UNREACHABLE',
          message: isTimeout
            ? 'Backend request timed out while the free Render service was waking up. Please retry in a few seconds.'
            : 'Unable to reach the configured backend service.',
        },
      });
    } finally {
      clearTimeout(timer);
    }
  };
}

export default createProxyHandler();
