import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
// @ts-expect-error JS serverless proxy module outside frontend tsconfig
import { createProxyHandler, rewriteSetCookieForProxy, sanitizeApiSubpath } from '../../../api/proxy.js';
import {
  ApiClientError,
  apiClient,
  clearInMemoryCsrfToken,
  getApiBaseUrl,
} from '../api/client';

describe('API client production URL, same-origin proxy, and CSRF handling', () => {
  beforeEach(() => {
    clearInMemoryCsrfToken();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('uses same-origin /api/v1 in production when VITE_API_BASE_URL is unset and rejects localhost in prod', () => {
    vi.stubEnv('PROD', true);
    vi.stubEnv('VITE_API_BASE_URL', '');
    expect(getApiBaseUrl()).toBe('/api/v1');

    vi.stubEnv('VITE_API_BASE_URL', 'http://localhost:8001/api/v1');
    expect(() => getApiBaseUrl()).toThrowError(ApiClientError);
  });

  it('uses configured VITE_API_BASE_URL and strips trailing slash', () => {
    vi.stubEnv('PROD', true);
    vi.stubEnv('VITE_API_BASE_URL', 'https://fixmate-api.onrender.com/api/v1/');

    expect(getApiBaseUrl()).toBe('https://fixmate-api.onrender.com/api/v1');
  });

  it('stores CSRF token in memory from login response and sends X-CSRF-Token on mutations', async () => {
    vi.stubEnv('PROD', true);
    vi.stubEnv('VITE_API_BASE_URL', '');

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            user: {
              id: 2,
              full_name: 'Vercel User',
              email: 'v@example.com',
              role: 'user',
              is_active: true,
              created_at: '2026-12-05T10:00:00Z',
            },
            expires_in: 3600,
            csrf_token: 'in-mem-csrf-xyz',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: 10,
            name: 'Proj',
            root_path: '/ws/proj',
            repository_url: null,
            language: 'Python',
            description: null,
            status: 'active',
            file_count: 0,
            created_at: '2026-12-05T10:00:00Z',
            updated_at: '2026-12-05T10:00:00Z',
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(new Response(null, { status: 204 }));

    vi.stubGlobal('fetch', fetchMock);

    await apiClient.login({ email: 'v@example.com', password: 'Password123' });
    expect(localStorage.length).toBe(0);

    await apiClient.createProject({ name: 'Proj', language: 'Python' });
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/projects');
    const mutationCallInit = fetchMock.mock.calls[1][1] as RequestInit;
    expect((mutationCallInit.headers as Record<string, string>)['X-CSRF-Token']).toBe(
      'in-mem-csrf-xyz'
    );
    expect(mutationCallInit.credentials).toBe('include');

    await apiClient.logout();
    vi.unstubAllGlobals();
  });

  it('validates Vercel proxy path sanitization, Set-Cookie rewriting, and forwarding', async () => {
    expect(sanitizeApiSubpath('auth/login')).toBe('auth/login');
    expect(sanitizeApiSubpath('../secret')).toBeNull();
    expect(sanitizeApiSubpath('https://evil.com')).toBeNull();

    expect(
      rewriteSetCookieForProxy('fixmate_access_token=abc; Path=/; Domain=onrender.com; HttpOnly; SameSite=None; Secure', true)
    ).toBe('fixmate_access_token=abc; Path=/; HttpOnly; SameSite=Lax; Secure');

    vi.stubEnv('RENDER_API_URL', 'https://fixmate-backend.onrender.com');
    const upstreamFetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': 'tok-123',
          'Set-Cookie': 'fixmate_access_token=jwt; Path=/; HttpOnly; SameSite=None; Secure',
        },
      })
    );
    const handler = createProxyHandler(upstreamFetch as unknown as typeof fetch);

    const headersSent: Record<string, unknown> = {};
    let sentStatus = 0;
    let sentBody: unknown = null;
    const mockRes = {
      setHeader: (k: string, v: unknown) => {
        headersSent[k] = v;
      },
      status: (code: number) => {
        sentStatus = code;
        return {
          json: (b: unknown) => {
            sentBody = b;
          },
          send: (b: unknown) => {
            sentBody = b;
          },
        };
      },
    };

    await handler(
      {
        method: 'POST',
        query: { path: 'projects', project_id: '5' },
        headers: { cookie: 'fixmate_access_token=jwt', 'x-csrf-token': 'tok-123', host: 'app.vercel.app' },
        body: { name: 'Demo' },
      },
      mockRes
    );

    expect(upstreamFetch).toHaveBeenCalledTimes(1);
    expect(upstreamFetch.mock.calls[0][0]).toBe(
      'https://fixmate-backend.onrender.com/api/v1/projects?project_id=5'
    );
    expect(sentStatus).toBe(200);
    expect(headersSent['X-CSRF-Token']).toBe('tok-123');
    expect(sentBody).toBeTruthy();
    expect(new TextDecoder().decode(sentBody as Uint8Array)).toBe(JSON.stringify({ ok: true }));
  });

  it('returns 504 BACKEND_TIMEOUT with Retry-After header when Render cold-start aborts', async () => {
    vi.stubEnv('RENDER_API_URL', 'https://fixmate-backend.onrender.com');
    const abortErr = new Error('The operation was aborted.');
    abortErr.name = 'AbortError';
    const upstreamFetch = vi.fn().mockRejectedValue(abortErr);
    const handler = createProxyHandler(upstreamFetch as unknown as typeof fetch);

    const headersSent: Record<string, unknown> = {};
    let sentStatus = 0;
    let sentBody: unknown = null;
    const mockRes = {
      setHeader: (k: string, v: unknown) => {
        headersSent[k] = v;
      },
      status: (code: number) => {
        sentStatus = code;
        return {
          json: (b: unknown) => {
            sentBody = b;
          },
          send: (b: unknown) => {
            sentBody = b;
          },
        };
      },
    };

    await handler(
      { method: 'GET', query: { path: 'health' }, headers: {} },
      mockRes
    );

    expect(sentStatus).toBe(504);
    expect(headersSent['Retry-After']).toBe('5');
    expect((sentBody as { error: { code: string } }).error.code).toBe('BACKEND_TIMEOUT');
  });

  it('returns 502 BACKEND_UNREACHABLE when upstream fetch rejects with network error', async () => {
    vi.stubEnv('RENDER_API_URL', 'https://fixmate-backend.onrender.com');
    const upstreamFetch = vi.fn().mockRejectedValue(new Error('ECONNREFUSED'));
    const handler = createProxyHandler(upstreamFetch as unknown as typeof fetch);

    let sentStatus = 0;
    let sentBody: unknown = null;
    const mockRes = {
      setHeader: () => {},
      status: (code: number) => {
        sentStatus = code;
        return {
          json: (b: unknown) => {
            sentBody = b;
          },
          send: (b: unknown) => {
            sentBody = b;
          },
        };
      },
    };

    await handler(
      { method: 'GET', query: { path: 'health' }, headers: {} },
      mockRes
    );

    expect(sentStatus).toBe(502);
    expect((sentBody as { error: { code: string } }).error.code).toBe('BACKEND_UNREACHABLE');
  });
});
