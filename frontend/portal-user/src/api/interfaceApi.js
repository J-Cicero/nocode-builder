import { client } from './client.js';

export const INTERFACE_PATHS = {
  byProject: (projectId) => `/interface/${projectId}`,
  pages: (projectId) => `/interface/${projectId}/pages`,
  pageById: (pageId) => `/interface/pages/${pageId}`,
  pageComponents: (pageId) => `/interface/pages/${pageId}/composants`,
  componentById: (componentId) => `/interface/composants/${componentId}`,
  reorderComponents: (pageId) => `/interface/pages/${pageId}/composants/reorder`,
  pageSections: (pageId) => `/interface/pages/${pageId}/sections`,
  sectionById: (sectionId) => `/interface/sections/${sectionId}`,
};

export const interfaceApi = {
  getInterface: (projectId, opts = {}) =>
    client.get(INTERFACE_PATHS.byProject(projectId), {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  createPage: (projectId, payload, opts = {}) =>
    client.post(INTERFACE_PATHS.pages(projectId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  updatePage: (pageId, payload, opts = {}) =>
    client.patch(INTERFACE_PATHS.pageById(pageId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  deletePage: (pageId, opts = {}) => client.delete(INTERFACE_PATHS.pageById(pageId), opts),

  createComponent: (pageId, payload, opts = {}) =>
    client.post(INTERFACE_PATHS.pageComponents(pageId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  updateComponent: (componentId, payload, opts = {}) =>
    client.patch(INTERFACE_PATHS.componentById(componentId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  deleteComponent: (componentId, opts = {}) =>
    client.delete(INTERFACE_PATHS.componentById(componentId), opts),

  reorderComponents: (pageId, payload, opts = {}) =>
    client.post(INTERFACE_PATHS.reorderComponents(pageId), payload, opts),

  getPageSections: (pageId, opts = {}) =>
    client.get(INTERFACE_PATHS.pageSections(pageId), {
      ...opts,
      validateData: (d) => Array.isArray(d),
    }),

  createSection: (pageId, payload, opts = {}) =>
    client.post(INTERFACE_PATHS.pageSections(pageId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  updateSection: (sectionId, payload, opts = {}) =>
    client.patch(INTERFACE_PATHS.sectionById(sectionId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  deleteSection: (sectionId, opts = {}) =>
    client.delete(INTERFACE_PATHS.sectionById(sectionId), opts),
};

export default interfaceApi;
