import { client, setTokens, clearTokens } from './client.js';

export const AUTH_PATHS = {
  login: '/auth/login',
  register: '/auth/register',
  refresh: '/auth/refresh',
  me: '/auth/me',
};

export const authApi = {
  login: async (email, password, opts = {}) => {
    const res = await client.post(
      AUTH_PATHS.login,
      { email, password },
      {
        ...opts,
        service: 'iam',
        skipAuth: true,
        skipUnauthorizedEvent: true,
        validateData: (d) => Boolean(d && typeof d.access_token === 'string'),
      }
    );
    setTokens(res.data.access_token, res.data.refresh_token);
    return res;
  },

  register: (payload, opts = {}) =>
    client.post(
      AUTH_PATHS.register,
      {
        email: payload.email,
        name: payload.name,
        surname: payload.surname,
        password: payload.password,
        tenant_id: payload.tenant_id || null,
        preferred_locale: payload.preferred_locale || 'fr',
      },
      {
        ...opts,
        service: 'iam',
        skipAuth: true,
        skipUnauthorizedEvent: true,
        validateData: (d) => Boolean(d && typeof d === 'object'),
      }
    ),

  refresh: (refresh_token, opts = {}) =>
    client.post(
      AUTH_PATHS.refresh,
      { refresh_token },
      {
        ...opts,
        service: 'iam',
        skipAuth: true,
        skipUnauthorizedEvent: true,
        validateData: (d) => Boolean(d && typeof d.access_token === 'string'),
      }
    ),

  me: (opts = {}) =>
    client.get(AUTH_PATHS.me, {
      ...opts,
      service: 'iam',
      validateData: (d) => Boolean(d && typeof d === 'object' && d.email),
    }),

  logout: () => {
    clearTokens();
  },
};

export default authApi;
