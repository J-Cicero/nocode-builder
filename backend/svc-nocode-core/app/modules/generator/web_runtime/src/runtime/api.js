/**
 * Client API sans dépendance pour l'application web exportée.
 * Utilise uniquement fetch natif (injectable pour les tests), AbortController (timeout 15s)
 * et un stockage de jeton en mémoire + sessionStorage uniquement (jamais dans URL, DOM ou console).
 */

const DEFAULT_TIMEOUT_MS = 15000;

let _baseUrl = null;
let _fetchImpl = null;
let _timeoutMs = DEFAULT_TIMEOUT_MS;
let _storageKey = 'enoc_app_token';
let _memoryToken = null;
const _expiredListeners = new Set();

export function validateApiUrl(rawUrl) {
  if (typeof rawUrl !== 'string') {
    return null;
  }
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return null;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return null;
    }
    if (parsed.username || parsed.password || parsed.hash) {
      return null;
    }
    const normalized = parsed.toString().replace(/\/+$/, '');
    return normalized;
  } catch {
    return null;
  }
}

export function configureApi({ apiUrl, fetchImpl, timeoutMs, storageKey } = {}) {
  if (apiUrl !== undefined) {
    _baseUrl = validateApiUrl(apiUrl);
  }
  if (fetchImpl !== undefined) {
    _fetchImpl = fetchImpl;
  }
  if (typeof timeoutMs === 'number' && timeoutMs > 0) {
    _timeoutMs = timeoutMs;
  }
  if (typeof storageKey === 'string' && storageKey.trim()) {
    _storageKey = storageKey.trim();
  }
  return { apiUrl: _baseUrl };
}

export function getApiBaseUrl() {
  return _baseUrl;
}

function getSessionStorage() {
  try {
    if (typeof globalThis !== 'undefined' && globalThis.sessionStorage) {
      return globalThis.sessionStorage;
    }
  } catch {
    return null;
  }
  return null;
}

export function getToken() {
  if (_memoryToken) {
    return _memoryToken;
  }
  const store = getSessionStorage();
  if (store) {
    try {
      const saved = store.getItem(_storageKey);
      if (saved) {
        _memoryToken = saved;
        return saved;
      }
    } catch {
      return null;
    }
  }
  return null;
}

export function setToken(token) {
  _memoryToken = typeof token === 'string' && token ? token : null;
  const store = getSessionStorage();
  if (store) {
    try {
      if (_memoryToken) {
        store.setItem(_storageKey, _memoryToken);
      } else {
        store.removeItem(_storageKey);
      }
    } catch {
      // Ignore storage quota / privacy mode errors
    }
  }
}

export function clearToken() {
  setToken(null);
}

export function onAuthExpired(listener) {
  _expiredListeners.add(listener);
  return () => {
    _expiredListeners.delete(listener);
  };
}

function emitAuthExpired() {
  clearToken();
  for (const listener of _expiredListeners) {
    try {
      listener();
    } catch {
      // Ignore listener errors
    }
  }
  if (typeof window !== 'undefined' && typeof CustomEvent !== 'undefined') {
    try {
      window.dispatchEvent(new CustomEvent('auth:expired'));
    } catch {
      // Ignore dispatch errors
    }
  }
}

function getFetch() {
  return _fetchImpl || globalThis.fetch;
}

export async function loadRuntimeConfig(storageKey) {
  if (storageKey) {
    configureApi({ storageKey });
  }
  const fetchFn = getFetch();
  if (typeof fetchFn !== 'function') {
    _baseUrl = null;
    return { ok: false, error: "URL de l'API invalide ou absente" };
  }
  try {
    const res = await fetchFn('./config.json', {
      method: 'GET',
      headers: { Accept: 'application/json' },
    });
    if (!res || !res.ok) {
      _baseUrl = null;
      return { ok: false, error: "URL de l'API invalide ou absente" };
    }
    const data = await res.json();
    const valid = validateApiUrl(data?.apiUrl);
    if (!valid) {
      _baseUrl = null;
      return { ok: false, error: "URL de l'API invalide ou absente" };
    }
    _baseUrl = valid;
    return { ok: true, apiUrl: valid };
  } catch {
    _baseUrl = null;
    return { ok: false, error: "URL de l'API invalide ou absente" };
  }
}

export function createApiError({ status = 0, code = 'ERROR', message = 'Erreur inattendue', fieldErrors = {} }) {
  const err = new Error(message);
  err.status = status;
  err.code = code;
  err.message = message;
  err.fieldErrors = fieldErrors;
  return err;
}

function extractFieldErrors(detail) {
  const fieldErrors = {};
  if (Array.isArray(detail)) {
    for (const item of detail) {
      if (!item || typeof item !== 'object') {
        continue;
      }
      const loc = Array.isArray(item.loc) ? item.loc : [];
      const field = loc.length > 0 ? String(loc[loc.length - 1]) : '_form';
      if (!fieldErrors[field]) {
        fieldErrors[field] = String(item.msg || 'Valeur invalide');
      }
    }
  }
  return fieldErrors;
}

async function request(path, { method = 'GET', body, auth = true } = {}) {
  if (!_baseUrl) {
    throw createApiError({
      status: 0,
      code: 'INVALID_CONFIG',
      message: "URL de l'API invalide ou absente",
    });
  }

  const fetchFn = getFetch();
  const headers = {
    Accept: 'application/json',
  };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (auth) {
    const token = getToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  let timer = null;
  if (controller) {
    timer = setTimeout(() => controller.abort(), _timeoutMs);
  }

  let response;
  try {
    response = await fetchFn(`${_baseUrl}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller ? controller.signal : undefined,
    });
  } catch (err) {
    if (err && err.name === 'AbortError') {
      throw createApiError({
        status: 0,
        code: 'TIMEOUT',
        message: 'Le serveur met trop de temps à répondre',
      });
    }
    throw createApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Impossible de joindre le serveur',
    });
  } finally {
    if (timer !== null) {
      clearTimeout(timer);
    }
  }

  if (response.status === 204) {
    return null;
  }

  let payload = null;
  const rawText = await response.text();
  if (rawText) {
    try {
      payload = JSON.parse(rawText);
    } catch {
      if (response.status >= 500) {
        throw createApiError({
          status: response.status,
          code: 'SERVER_ERROR',
          message: 'Erreur interne du serveur',
        });
      }
      throw createApiError({
        status: response.status,
        code: 'INVALID_RESPONSE',
        message: 'Réponse inattendue du serveur',
      });
    }
  } else if (response.ok) {
    throw createApiError({
      status: response.status,
      code: 'INVALID_RESPONSE',
      message: 'Réponse inattendue du serveur',
    });
  }

  if (!response.ok) {
    if (response.status >= 500) {
      throw createApiError({
        status: response.status,
        code: 'SERVER_ERROR',
        message: 'Erreur interne du serveur',
      });
    }
    if (response.status === 401) {
      if (auth) {
        emitAuthExpired();
      }
      const msg =
        payload && typeof payload.detail === 'string'
          ? payload.detail
          : 'Connexion requise';
      throw createApiError({
        status: 401,
        code: 'UNAUTHORIZED',
        message: msg,
      });
    }
    if (response.status === 422) {
      const fieldErrors = extractFieldErrors(payload?.detail);
      const msg =
        typeof payload?.detail === 'string'
          ? payload.detail
          : 'Veuillez vérifier les champs du formulaire';
      throw createApiError({
        status: 422,
        code: 'VALIDATION_ERROR',
        message: msg,
        fieldErrors,
      });
    }
    if (response.status === 409) {
      const code = typeof payload?.code === 'string' ? payload.code : 'CONFLICT';
      const msg =
        typeof payload?.detail === 'string'
          ? payload.detail
          : code === 'HAS_CHILDREN'
            ? 'Impossible de supprimer : des enregistrements liés existent'
            : 'Conflit de données';
      throw createApiError({
        status: 409,
        code,
        message: msg,
      });
    }
    const fallbackMsg =
      typeof payload?.detail === 'string'
        ? payload.detail
        : `Erreur HTTP ${response.status}`;
    throw createApiError({
      status: response.status,
      code: 'HTTP_ERROR',
      message: fallbackMsg,
    });
  }

  return payload;
}

export async function login({ email, password }) {
  const data = await request('/api/auth/login', {
    method: 'POST',
    body: { email, password },
    auth: false,
  });
  if (!data || typeof data.access_token !== 'string') {
    throw createApiError({
      status: 200,
      code: 'INVALID_RESPONSE',
      message: 'Réponse inattendue du serveur',
    });
  }
  setToken(data.access_token);
  return data;
}

export async function register({ email, password }) {
  return request('/api/auth/register', {
    method: 'POST',
    body: { email, password },
    auth: false,
  });
}

export function logout() {
  clearToken();
}

export async function me() {
  return request('/api/auth/me', { method: 'GET', auth: true });
}

export async function list(table, { limit = 50, offset = 0 } = {}) {
  const qs = `limit=${encodeURIComponent(limit)}&offset=${encodeURIComponent(offset)}`;
  const data = await request(`/api/${encodeURIComponent(table)}?${qs}`, {
    method: 'GET',
    auth: true,
  });
  if (!data || !Array.isArray(data.items) || typeof data.total !== 'number') {
    throw createApiError({
      status: 200,
      code: 'INVALID_RESPONSE',
      message: 'Réponse inattendue du serveur',
    });
  }
  return data;
}

export async function create(table, payload) {
  return request(`/api/${encodeURIComponent(table)}`, {
    method: 'POST',
    body: payload,
    auth: true,
  });
}

export async function update(table, id, payload) {
  return request(`/api/${encodeURIComponent(table)}/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: payload,
    auth: true,
  });
}

export async function remove(table, id) {
  return request(`/api/${encodeURIComponent(table)}/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    auth: true,
  });
}
