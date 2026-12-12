import { client } from './client.js';

export const GENERATOR_PATHS = {
  byProject: (projectId) => `/generator/${projectId}`,
  byGeneration: (trackingId) => `/generator/generation/${trackingId}`,
  download: (trackingId) => `/generator/download/${trackingId}`,
  deployPreview: (projectId) => `/generator/${projectId}/deploy-preview`,
};

export const generatorApi = {
  generate: (projectId, payload = {}, opts = {}) =>
    client.post(GENERATOR_PATHS.byProject(projectId), payload, {
      timeoutMs: 90000,
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object' && d.tracking_id),
    }),

  list: (projectId, opts = {}) =>
    client.get(GENERATOR_PATHS.byProject(projectId), {
      ...opts,
      validateData: (d) => Array.isArray(d) || Boolean(d && typeof d === 'object' && Array.isArray(d.generations)),
    }),

  getById: (trackingId, opts = {}) =>
    client.get(GENERATOR_PATHS.byGeneration(trackingId), {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  download: (trackingId, opts = {}) =>
    client.get(GENERATOR_PATHS.download(trackingId), {
      timeoutMs: 90000,
      ...opts,
      responseType: 'blob',
    }),

  deployPreview: (projectId, opts = {}) =>
    client.post(GENERATOR_PATHS.deployPreview(projectId), undefined, {
      timeoutMs: 60000,
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),
};

export default generatorApi;
