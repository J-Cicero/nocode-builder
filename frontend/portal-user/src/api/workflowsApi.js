import { client } from './client.js';

export const WORKFLOWS_PATHS = {
  byProject: (projectId) => `/workflows/${projectId}`,
  byId: (trackingId) => `/workflows/${trackingId}`,
  executions: (workflowId) => `/workflows/${workflowId}/executions`,
  graph: (workflowId) => `/workflows/${workflowId}/graph`,
};

export const workflowsApi = {
  list: (projectId, opts = {}) =>
    client.get(WORKFLOWS_PATHS.byProject(projectId), {
      ...opts,
      validateData: (d) => Array.isArray(d),
    }),

  create: (projectId, payload, opts = {}) =>
    client.post(WORKFLOWS_PATHS.byProject(projectId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  update: (trackingId, payload, opts = {}) =>
    client.patch(WORKFLOWS_PATHS.byId(trackingId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  remove: (trackingId, opts = {}) => client.delete(WORKFLOWS_PATHS.byId(trackingId), opts),

  executions: (workflowId, opts = {}) =>
    client.get(WORKFLOWS_PATHS.executions(workflowId), {
      ...opts,
      validateData: (d) => Array.isArray(d),
    }),

  getGraph: (workflowId, opts = {}) =>
    client.get(WORKFLOWS_PATHS.graph(workflowId), {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  saveGraph: (workflowId, payload, opts = {}) =>
    client.put(WORKFLOWS_PATHS.graph(workflowId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),
};

export default workflowsApi;
