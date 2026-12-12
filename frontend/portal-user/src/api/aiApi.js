import { client } from './client.js';

export const AI_PATHS = {
  chat: (projectId) => `/ai/projects/${projectId}/chat`,
  history: (projectId) => `/ai/projects/${projectId}/history`,
  generateSchema: (projectId) => `/ai/projects/${projectId}/generate-schema`,
  generateInterface: (projectId) => `/ai/projects/${projectId}/generate-interface`,
  generateApp: (projectId) => `/ai/projects/${projectId}/generate-app`,
  models: '/ai/models',
  adminProviders: '/ai/admin/providers',
  adminProviderById: (id) => `/ai/admin/providers/${id}`,
  adminProviderTest: (id) => `/ai/admin/providers/${id}/test`,
  adminModels: '/ai/admin/models',
  adminModelById: (id) => `/ai/admin/models/${id}`,
  adminModelTest: (id) => `/ai/admin/models/${id}/test`,
};

export const aiApi = {
  chat: (projectId, payload, opts = {}) =>
    client.post(AI_PATHS.chat(projectId), payload, {
      timeoutMs: 90000,
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  history: (projectId, opts = {}) =>
    client.get(AI_PATHS.history(projectId), {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  clearHistory: (projectId, opts = {}) => client.delete(AI_PATHS.history(projectId), opts),

  generateSchema: (projectId, payload, { replace = false, ...opts } = {}) =>
    client.post(AI_PATHS.generateSchema(projectId), payload, {
      timeoutMs: 90000,
      query: replace ? { replace: 'true' } : undefined,
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  generateInterface: (projectId, payload, { replace = false, ...opts } = {}) =>
    client.post(AI_PATHS.generateInterface(projectId), payload, {
      timeoutMs: 90000,
      query: replace ? { replace: 'true' } : undefined,
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  generateApp: (projectId, payload, { replace = false, ...opts } = {}) =>
    client.post(AI_PATHS.generateApp(projectId), payload, {
      timeoutMs: 120000,
      query: replace ? { replace: 'true' } : undefined,
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  getModels: (opts = {}) =>
    client.get(AI_PATHS.models, {
      ...opts,
      validateData: (d) => Array.isArray(d),
    }),

  // Admin catalog endpoints (existing routes in OpenAPI)
  getAdminProviders: (opts = {}) =>
    client.get(AI_PATHS.adminProviders, { ...opts, validateData: (d) => Array.isArray(d) }),
  createAdminProvider: (payload, opts = {}) =>
    client.post(AI_PATHS.adminProviders, payload, opts),
  updateAdminProvider: (id, payload, opts = {}) =>
    client.patch(AI_PATHS.adminProviderById(id), payload, opts),
  deleteAdminProvider: (id, opts = {}) => client.delete(AI_PATHS.adminProviderById(id), opts),
  testAdminProvider: (id, opts = {}) => client.post(AI_PATHS.adminProviderTest(id), undefined, opts),

  getAdminModels: (opts = {}) =>
    client.get(AI_PATHS.adminModels, { ...opts, validateData: (d) => Array.isArray(d) }),
  createAdminModel: (payload, opts = {}) => client.post(AI_PATHS.adminModels, payload, opts),
  updateAdminModel: (id, payload, opts = {}) =>
    client.patch(AI_PATHS.adminModelById(id), payload, opts),
  deleteAdminModel: (id, opts = {}) => client.delete(AI_PATHS.adminModelById(id), opts),
  testAdminModel: (id, opts = {}) => client.post(AI_PATHS.adminModelTest(id), undefined, opts),
};

export default aiApi;
