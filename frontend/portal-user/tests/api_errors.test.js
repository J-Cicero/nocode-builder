import { describe, it, expect, beforeEach, vi } from 'vitest';
import {
  configureClient,
  clearTokens,
  setTokens,
  getAccessToken,
  sanitizeNextPath,
  ApiError,
} from '../src/api/client';
import authApi from '../src/api/authApi';
import projectsApi from '../src/api/projectsApi';
import templatesApi from '../src/api/templatesApi';
import schemaApi from '../src/api/schemaApi';
import interfaceApi from '../src/api/interfaceApi';
import generatorApi from '../src/api/generatorApi';
import aiApi from '../src/api/aiApi';
import workflowsApi from '../src/api/workflowsApi';

function mockResponse(status, body, contentType = 'application/json') {
  const textBody = typeof body === 'string' ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: {
      get: (k) => (k.toLowerCase() === 'content-type' ? contentType : null),
    },
    text: async () => textBody,
    blob: async () => new Blob([textBody]),
  };
}

describe('Lot 10d — Couche API unique et normalisation des erreurs', () => {
  beforeEach(() => {
    clearTokens();
    configureClient({
      apiBaseUrl: 'http://api.test/api/nocode/api',
      iamBaseUrl: 'http://api.test/api/iam',
      timeoutMs: 200,
      onUnauthorized: null,
    });
  });

  it('sanitizeNextPath refuse les URL externes et javascript:', () => {
    expect(sanitizeNextPath('/app/editor/123')).toBe('/app/editor/123');
    expect(sanitizeNextPath('https://evil.example/phish')).toBe('/app/dashboard');
    expect(sanitizeNextPath('//evil.example')).toBe('/app/dashboard');
    expect(sanitizeNextPath('javascript:alert(1)')).toBe('/app/dashboard');
    expect(sanitizeNextPath('/login?next=/app')).toBe('/app/dashboard');
  });

  const modules = [
    ['projectsApi.getAll', () => projectsApi.getAll()],
    ['templatesApi.list', () => templatesApi.list()],
    ['schemaApi.getSchema', () => schemaApi.getSchema('p1')],
    ['interfaceApi.getInterface', () => interfaceApi.getInterface('p1')],
    ['generatorApi.list', () => generatorApi.list('p1')],
    ['aiApi.getModels', () => aiApi.getModels()],
    ['workflowsApi.list', () => workflowsApi.list('p1')],
    ['authApi.me', () => authApi.me()],
  ];

  for (const [label, fn] of modules) {
    it(`${label} normalise réseau, timeout, 401, 403, 404, 409, 422, 500, non-JSON, forme invalide`, async () => {
      // Réseau coupé
      configureClient({ fetchImpl: vi.fn().mockRejectedValue(new TypeError('Failed to fetch')) });
      await expect(fn()).rejects.toMatchObject({ status: 0, code: 'NETWORK_ERROR', message: 'Impossible de joindre le serveur.' });

      // Timeout
      configureClient({
        timeoutMs: 30,
        fetchImpl: vi.fn().mockImplementation(
          (_url, { signal }) =>
            new Promise((_res, rej) => {
              signal.addEventListener('abort', () => rej(Object.assign(new Error('Aborted'), { name: 'AbortError' })));
            })
        ),
      });
      await expect(fn()).rejects.toMatchObject({ status: 0, code: 'TIMEOUT' });
      configureClient({ timeoutMs: 500 });

      // 401 -> efface le jeton et déclenche auth:expired
      setTokens('secret-jwt-token-xyz', 'secret-refresh-xyz');
      const expiredSpy = vi.fn();
      window.addEventListener('auth:expired', expiredSpy);
      configureClient({ fetchImpl: vi.fn().mockResolvedValue(mockResponse(401, { detail: 'Token expired' })) });
      await expect(fn()).rejects.toMatchObject({ status: 401, message: 'Session expirée.' });
      expect(getAccessToken()).toBeNull();
      expect(expiredSpy).toHaveBeenCalledTimes(1);
      window.removeEventListener('auth:expired', expiredSpy);

      // 403
      configureClient({ fetchImpl: vi.fn().mockResolvedValue(mockResponse(403, { detail: 'Interdit' })) });
      await expect(fn()).rejects.toMatchObject({ status: 403, message: 'Interdit' });

      // 404
      configureClient({ fetchImpl: vi.fn().mockResolvedValue(mockResponse(404, { detail: 'Not found' })) });
      await expect(fn()).rejects.toMatchObject({ status: 404, message: 'Introuvable.' });

      // 409
      configureClient({ fetchImpl: vi.fn().mockResolvedValue(mockResponse(409, { code: 'PROJECT_NOT_EMPTY', detail: 'Non vide' })) });
      await expect(fn()).rejects.toMatchObject({ status: 409, code: 'PROJECT_NOT_EMPTY' });

      // 422 avec fieldErrors
      configureClient({
        fetchImpl: vi.fn().mockResolvedValue(
          mockResponse(422, { detail: [{ loc: ['body', 'name'], msg: 'Trop long' }] })
        ),
      });
      await expect(fn()).rejects.toMatchObject({ status: 422, fieldErrors: { name: 'Trop long' } });

      // 500 -> message générique sans détail technique
      configureClient({
        fetchImpl: vi.fn().mockResolvedValue(mockResponse(500, { detail: 'Traceback psycopg2 secret SQL' })),
      });
      try {
        await fn();
        throw new Error('Should have rejected');
      } catch (err) {
        expect(err).toBeInstanceOf(ApiError);
        expect(err.status).toBe(500);
        expect(err.message).toBe('Le serveur a rencontré un problème.');
        expect(err.message).not.toContain('Traceback');
      }

      // Réponse non JSON
      configureClient({
        fetchImpl: vi.fn().mockResolvedValue(mockResponse(200, '<html>502 Bad Gateway</html>', 'text/html')),
      });
      await expect(fn()).rejects.toMatchObject({ code: 'INVALID_RESPONSE', message: 'Réponse inattendue du serveur.' });

      // Forme inattendue (ex. nombre primitif)
      configureClient({
        fetchImpl: vi.fn().mockResolvedValue(mockResponse(200, 42)),
      });
      await expect(fn()).rejects.toMatchObject({ code: 'INVALID_RESPONSE', message: 'Réponse inattendue du serveur.' });
    });
  }

  it('reconnaît et traduit tous les codes AI_* du lot 3', async () => {
    const cases = [
      [503, 'AI_NOT_CONFIGURED', "L'IA n'est pas configurée sur ce serveur."],
      [503, 'AI_RATE_LIMITED', 'Trop de demandes, réessayez dans un instant.'],
      [504, 'AI_TIMEOUT', "Le service d'IA a mis trop de temps à répondre. Veuillez réessayer."],
      [502, 'AI_PROVIDER_AUTH', "Le service d'IA est indisponible."],
      [502, 'AI_PROVIDER_ERROR', "Le service d'IA est indisponible."],
      [502, 'AI_INVALID_OUTPUT', "L'IA n'a pas produit un résultat valide."],
    ];
    for (const [status, code, expectedMsg] of cases) {
      configureClient({
        fetchImpl: vi.fn().mockResolvedValue(mockResponse(status, { code, detail: 'raw' })),
      });
      await expect(aiApi.generateApp('p1', { description: 'test' })).rejects.toMatchObject({
        status,
        code,
        message: expectedMsg,
      });
    }
  });
});
