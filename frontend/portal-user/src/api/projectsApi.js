import { client } from './client.js';

export const PROJECTS_PATHS = {
  list: '/projects/',
  byId: (trackingId) => `/projects/${trackingId}`,
  status: (trackingId) => `/projects/${trackingId}/status`,
  duplicate: (trackingId) => `/projects/${trackingId}/duplicate`,
};

export const projectsApi = {
  getAll: (opts = {}) =>
    client.get(PROJECTS_PATHS.list, {
      ...opts,
      validateData: (d) => Array.isArray(d) || Boolean(d && typeof d === 'object' && Array.isArray(d.projects)),
    }),

  getById: (trackingId, opts = {}) =>
    client.get(PROJECTS_PATHS.byId(trackingId), {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object' && d.tracking_id),
    }),

  create: (payload, opts = {}) =>
    client.post(PROJECTS_PATHS.list, payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object' && d.tracking_id),
    }),

  update: (trackingId, updates, opts = {}) =>
    client.patch(PROJECTS_PATHS.byId(trackingId), updates, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  updateStatus: (trackingId, status, opts = {}) =>
    client.patch(
      PROJECTS_PATHS.status(trackingId),
      { status },
      {
        ...opts,
        validateData: (d) => Boolean(d && typeof d === 'object'),
      }
    ),

  delete: (trackingId, opts = {}) => client.delete(PROJECTS_PATHS.byId(trackingId), opts),

  duplicate: (trackingId, opts = {}) =>
    client.post(PROJECTS_PATHS.duplicate(trackingId), undefined, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object' && d.tracking_id),
    }),
};

export default projectsApi;
