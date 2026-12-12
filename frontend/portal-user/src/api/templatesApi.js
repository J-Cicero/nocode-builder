import { client } from './client.js';

export const TEMPLATES_PATHS = {
  list: '/templates',
  instantiate: (templateId) => `/templates/${templateId}/instantiate`,
};

export const templatesApi = {
  list: (opts = {}) =>
    client.get(TEMPLATES_PATHS.list, {
      ...opts,
      validateData: (d) => Array.isArray(d),
    }),

  instantiate: (templateId, payload, opts = {}) =>
    client.post(TEMPLATES_PATHS.instantiate(templateId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object' && d.tracking_id),
    }),
};

export default templatesApi;
