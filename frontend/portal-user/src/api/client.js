/**
 * Client HTTP unique pour portal-user (Lot 10).
 * - Utilise fetch natif + AbortController (timeout 30 s par défaut)
 * - Normalise toutes les erreurs en { status, code, message, fieldErrors }
 * - Reconnaît et traduit les codes métier (AI_*, PROJECT_NOT_EMPTY, EXPORT_*, HAS_CHILDREN)
 * - Gère 401 : effacement de la session + événement global "auth:expired"
 * - Ne journalise jamais de jeton, mot de passe ou e-mail
 */

export const ACCESS_TOKEN_KEY = 'platform.access_token';
export const REFRESH_TOKEN_KEY = 'platform.refresh_token';
export const DEFAULT_TIMEOUT_MS = 30000;

const CODE_MESSAGES = {
  AI_NOT_CONFIGURED: "L'IA n'est pas configurée sur ce serveur.",
  AI_RATE_LIMITED: 'Trop de demandes, réessayez dans un instant.',
  AI_TIMEOUT: "Le service d'IA a mis trop de temps à répondre. Veuillez réessayer.",
  AI_PROVIDER_AUTH: "Le service d'IA est indisponible.",
  AI_PROVIDER_ERROR: "Le service d'IA est indisponible.",
  AI_INVALID_OUTPUT: "L'IA n'a pas produit un résultat valide.",
  PROJECT_NOT_EMPTY: 'Ce projet contient déjà un schéma ou une interface.',
  EXPORT_INVALID_NAMES: "Certains noms de tables ou de champs ne sont pas valides pour l'export.",
  EXPORT_TOO_LARGE: "Le projet dépasse les limites de taille autorisées pour l'export.",
  HAS_CHILDREN: 'Impossible de supprimer cet élément car des données y sont rattachées.',
};

function readRuntimeBase(key, envKey, fallback) {
  if (typeof window !== 'undefined' && window.__APP_CONFIG__ && window.__APP_CONFIG__[key]) {
    return String(window.__APP_CONFIG__[key]).replace(/\/+$/, '');
  }
  if (typeof process !== 'undefined' && process.env && process.env[envKey]) {
    return String(process.env[envKey]).replace(/\/+$/, '');
  }
  return fallback;
}

let _apiBaseUrl = readRuntimeBase('apiBaseUrl', 'REACT_APP_API_BASE_URL', '/api/nocode/api');
let _iamBaseUrl = readRuntimeBase('iamBaseUrl', 'REACT_APP_IAM_URL', '/api/iam');
let _timeoutMs = DEFAULT_TIMEOUT_MS;
let _fetchImpl = null;
let _memoryToken = null;
let _memoryRefreshToken = null;
let _onUnauthorized = null;

export function configureClient({
  apiBaseUrl,
  iamBaseUrl,
  timeoutMs,
  fetchImpl,
  onUnauthorized,
} = {}) {
  if (apiBaseUrl !== undefined) {
    _apiBaseUrl = String(apiBaseUrl).replace(/\/+$/, '');
  }
  if (iamBaseUrl !== undefined) {
    _iamBaseUrl = String(iamBaseUrl).replace(/\/+$/, '');
  }
  if (typeof timeoutMs === 'number' && timeoutMs > 0) {
    _timeoutMs = timeoutMs;
  }
  if (fetchImpl !== undefined) {
    _fetchImpl = fetchImpl;
  }
  if (onUnauthorized !== undefined) {
    _onUnauthorized = onUnauthorized;
  }
}

export function getApiConfig() {
  return { apiBaseUrl: _apiBaseUrl, iamBaseUrl: _iamBaseUrl, timeoutMs: _timeoutMs };
}

function getStorage() {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      return window.localStorage;
    }
  } catch {
    return null;
  }
  return null;
}

export function emitAppError(err, fallback = 'Une erreur est survenue.') {
  const message = formatApiError(err) || fallback;
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
    window.dispatchEvent(new CustomEvent('app:error', { detail: { message } }));
  }
  return message;
}

export function getAccessToken() {
  if (_memoryToken) return _memoryToken;
  const st = getStorage();
  return st ? st.getItem(ACCESS_TOKEN_KEY) : null;
}

export function getRefreshToken() {
  if (_memoryRefreshToken) return _memoryRefreshToken;
  const st = getStorage();
  return st ? st.getItem(REFRESH_TOKEN_KEY) : null;
}

export function setTokens(accessToken, refreshToken) {
  _memoryToken = accessToken || null;
  if (refreshToken !== undefined) {
    _memoryRefreshToken = refreshToken || null;
  }
  const st = getStorage();
  if (st) {
    if (accessToken) st.setItem(ACCESS_TOKEN_KEY, accessToken);
    else st.removeItem(ACCESS_TOKEN_KEY);
    if (refreshToken !== undefined) {
      if (refreshToken) st.setItem(REFRESH_TOKEN_KEY, refreshToken);
      else st.removeItem(REFRESH_TOKEN_KEY);
    }
  }
}

export function clearTokens() {
  _memoryToken = null;
  _memoryRefreshToken = null;
  const st = getStorage();
  if (st) {
    st.removeItem(ACCESS_TOKEN_KEY);
    st.removeItem(REFRESH_TOKEN_KEY);
  }
}

/**
 * Valide un paramètre ?next= : accepte uniquement un chemin interne (/...) et
 * refuse toute URL externe (http:, https:, //, javascript:, etc.).
 */
export function sanitizeNextPath(nextPath, fallback = '/app/dashboard') {
  if (typeof nextPath !== 'string') return fallback;
  const trimmed = nextPath.trim();
  if (!trimmed.startsWith('/') || trimmed.startsWith('//')) return fallback;
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed)) return fallback;
  if (/[\r\n\0]/.test(trimmed)) return fallback;
  if (trimmed === '/login' || trimmed.startsWith('/login?') || trimmed.startsWith('/auth/')) {
    return fallback;
  }
  return trimmed;
}

export class ApiError extends Error {
  constructor({ status = 0, code = 'UNKNOWN_ERROR', message = 'Une erreur est survenue.', fieldErrors = {}, details = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.message = message;
    this.userMessage = message;
    this.fieldErrors = fieldErrors || {};
    this.details = details;
  }
}

export function formatApiError(err) {
  if (!err) return 'Une erreur inconnue est survenue.';
  if (err instanceof ApiError) return err.message;
  if (typeof err.userMessage === 'string' && err.userMessage) return err.userMessage;
  if (typeof err.message === 'string' && err.message) return err.message;
  return 'Une erreur est survenue.';
}

function parseFastApiFieldErrors(detail) {
  const fieldErrors = {};
  if (!Array.isArray(detail)) return fieldErrors;
  for (const item of detail) {
    if (!item || typeof item !== 'object') continue;
    const loc = Array.isArray(item.loc) ? item.loc : [];
    const field = loc.length > 0 ? String(loc[loc.length - 1]) : '_global';
    fieldErrors[field] = String(item.msg || 'Valeur invalide');
  }
  return fieldErrors;
}

function normalizeHttpError(status, payload) {
  const code = typeof payload?.code === 'string' ? payload.code : null;
  const detail = payload?.detail;
  const fieldErrors = status === 422 ? parseFastApiFieldErrors(detail) : {};

  if (code && CODE_MESSAGES[code]) {
    const serverDetail =
      typeof detail === 'string' && detail.trim()
        ? detail.trim()
        : Array.isArray(detail)
        ? detail.map((d) => (typeof d === 'string' ? d : d?.msg || '')).filter(Boolean).join(' ; ')
        : null;
    return new ApiError({
      status,
      code,
      message: CODE_MESSAGES[code],
      fieldErrors,
      details: payload?.errors || serverDetail || null,
    });
  }

  if (status === 401) {
    return new ApiError({ status: 401, code: code || 'UNAUTHORIZED', message: 'Session expirée.' });
  }
  if (status === 403) {
    return new ApiError({
      status: 403,
      code: code || 'FORBIDDEN',
      message: typeof detail === 'string' && detail ? detail : 'Accès refusé.',
    });
  }
  if (status === 404) {
    return new ApiError({ status: 404, code: code || 'NOT_FOUND', message: 'Introuvable.' });
  }
  if (status === 409) {
    return new ApiError({
      status: 409,
      code: code || 'CONFLICT',
      message: typeof detail === 'string' && detail ? detail : 'Conflit avec les données existantes.',
    });
  }
  if (status === 422) {
    let msg = 'Données invalides.';
    if (typeof detail === 'string' && detail.trim()) {
      msg = detail.trim();
    } else if (Array.isArray(detail) && detail.length > 0) {
      msg = detail
        .map((item) => {
          if (typeof item === 'string') return item;
          const field = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : 'champ';
          return `${field} : ${item?.msg || 'invalide'}`;
        })
        .join(' ; ');
    }
    return new ApiError({
      status: 422,
      code: code || 'VALIDATION_ERROR',
      message: msg,
      fieldErrors,
      details: detail || null,
    });
  }
  if (status >= 500) {
    return new ApiError({
      status,
      code: code || 'SERVER_ERROR',
      message: 'Le serveur a rencontré un problème.',
    });
  }

  return new ApiError({
    status,
    code: code || 'HTTP_ERROR',
    message: typeof detail === 'string' && detail ? detail : 'Une erreur est survenue.',
  });
}

function notifyUnauthorized() {
  clearTokens();
  if (typeof _onUnauthorized === 'function') {
    _onUnauthorized();
  }
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
    const current = `${window.location.pathname || '/'}${window.location.search || ''}`;
    const safeNext = sanitizeNextPath(current, '/app/dashboard');
    window.dispatchEvent(
      new CustomEvent('auth:expired', {
        detail: { next: safeNext },
      })
    );
  }
}

function getFetch() {
  if (_fetchImpl) return _fetchImpl;
  if (typeof fetch === 'function') {
    return fetch;
  }
  if (typeof window !== 'undefined' && typeof window.fetch === 'function') {
    return window.fetch.bind(window);
  }
  throw new ApiError({ status: 0, code: 'NO_FETCH', message: 'Client HTTP indisponible.' });
}

function buildUrl(base, path, query) {
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  let url = `${base}${cleanPath}`;
  if (query && typeof query === 'object') {
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null) {
        params.set(k, String(v));
      }
    }
    const qs = params.toString();
    if (qs) url += (url.includes('?') ? '&' : '?') + qs;
  }
  return url;
}

/**
 * Exécute une requête HTTP normalisée.
 * Retourne { data, status, headers } pour compatibilité avec les appelants existants.
 */
export async function request({
  service = 'nocode',
  method = 'GET',
  path,
  body,
  query,
  responseType = 'json',
  signal,
  timeoutMs = _timeoutMs,
  skipAuth = false,
  skipUnauthorizedEvent = false,
  validateData,
}) {
  const base = service === 'iam' ? _iamBaseUrl : _apiBaseUrl;
  const url = buildUrl(base, path, query);
  const fetchFn = getFetch();

  const headers = {};
  if (responseType === 'json') {
    headers.Accept = 'application/json';
  }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (!skipAuth) {
    const token = getAccessToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  const controller = new AbortController();
  let timedOut = false;
  let externalAborted = false;

  const onExternalAbort = () => {
    externalAborted = true;
    controller.abort();
  };
  if (signal) {
    if (signal.aborted) {
      throw new ApiError({ status: 0, code: 'ABORTED', message: 'Requête annulée.' });
    }
    signal.addEventListener('abort', onExternalAbort, { once: true });
  }

  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  let response;
  try {
    response = await fetchFn(url, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
  } catch (err) {
    clearTimeout(timer);
    if (signal) signal.removeEventListener('abort', onExternalAbort);
    if (externalAborted) {
      throw new ApiError({ status: 0, code: 'ABORTED', message: 'Requête annulée.' });
    }
    if (timedOut || err?.name === 'AbortError') {
      throw new ApiError({
        status: 0,
        code: 'TIMEOUT',
        message: 'La requête a expiré. Veuillez réessayer.',
      });
    }
    throw new ApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Impossible de joindre le serveur.',
    });
  }

  clearTimeout(timer);
  if (signal) signal.removeEventListener('abort', onExternalAbort);

  const status = response.status;

  if (status === 204) {
    return { data: null, status, headers: response.headers };
  }

  if (responseType === 'blob' && response.ok) {
    const blob = await response.blob();
    return { data: blob, status, headers: response.headers };
  }

  const contentType = (response.headers?.get?.('content-type') || '').toLowerCase();
  const rawText = await response.text();
  let parsed = null;
  if (rawText) {
    try {
      parsed = JSON.parse(rawText);
    } catch {
      if (response.ok) {
        throw new ApiError({
          status,
          code: 'INVALID_RESPONSE',
          message: 'Réponse inattendue du serveur.',
        });
      }
      parsed = null;
    }
  } else if (response.ok && responseType === 'json' && contentType && !contentType.includes('application/json')) {
    throw new ApiError({
      status,
      code: 'INVALID_RESPONSE',
      message: 'Réponse inattendue du serveur.',
    });
  }

  if (!response.ok) {
    if (status === 401 && !skipUnauthorizedEvent) {
      notifyUnauthorized();
    }
    throw normalizeHttpError(status, parsed);
  }

  if (responseType === 'json' && rawText && !contentType.includes('json') && parsed === null) {
    throw new ApiError({
      status,
      code: 'INVALID_RESPONSE',
      message: 'Réponse inattendue du serveur.',
    });
  }

  if (typeof validateData === 'function' && !validateData(parsed)) {
    throw new ApiError({
      status,
      code: 'INVALID_RESPONSE',
      message: 'Réponse inattendue du serveur.',
    });
  }

  return { data: parsed, status, headers: response.headers };
}

export const client = {
  get: (path, opts = {}) => request({ ...opts, method: 'GET', path }),
  post: (path, body, opts = {}) => request({ ...opts, method: 'POST', path, body }),
  put: (path, body, opts = {}) => request({ ...opts, method: 'PUT', path, body }),
  patch: (path, body, opts = {}) => request({ ...opts, method: 'PATCH', path, body }),
  delete: (path, opts = {}) => request({ ...opts, method: 'DELETE', path }),
};

export default client;
