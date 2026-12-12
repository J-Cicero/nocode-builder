import { client } from './client.js';

export const SCHEMA_PATHS = {
  schema: (projectId) => `/schema/projects/${projectId}`,
  tables: (projectId) => `/schema/projects/${projectId}/tables`,
  tableById: (tableId) => `/schema/tables/${tableId}`,
  tableFields: (tableId) => `/schema/tables/${tableId}/fields`,
  fieldById: (fieldId) => `/schema/fields/${fieldId}`,
  relations: (projectId) => `/schema/projects/${projectId}/relations`,
  relationById: (relationId) => `/schema/relations/${relationId}`,
};

export const schemaApi = {
  getSchema: (projectId, opts = {}) =>
    client.get(SCHEMA_PATHS.schema(projectId), {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  listTables: (projectId, opts = {}) =>
    client.get(SCHEMA_PATHS.tables(projectId), {
      ...opts,
      validateData: (d) => Array.isArray(d),
    }),

  createTable: (projectId, payload, opts = {}) =>
    client.post(SCHEMA_PATHS.tables(projectId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  updateTable: (tableId, payload, opts = {}) =>
    client.patch(SCHEMA_PATHS.tableById(tableId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  deleteTable: (tableId, opts = {}) => client.delete(SCHEMA_PATHS.tableById(tableId), opts),

  listFields: (tableId, opts = {}) =>
    client.get(SCHEMA_PATHS.tableFields(tableId), {
      ...opts,
      validateData: (d) => Array.isArray(d),
    }),

  createField: (tableId, payload, opts = {}) =>
    client.post(SCHEMA_PATHS.tableFields(tableId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  updateField: (fieldId, payload, opts = {}) =>
    client.patch(SCHEMA_PATHS.fieldById(fieldId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  deleteField: (fieldId, opts = {}) => client.delete(SCHEMA_PATHS.fieldById(fieldId), opts),

  listRelations: (projectId, opts = {}) =>
    client.get(SCHEMA_PATHS.relations(projectId), {
      ...opts,
      validateData: (d) => Array.isArray(d),
    }),

  createRelation: (projectId, payload, opts = {}) =>
    client.post(SCHEMA_PATHS.relations(projectId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  updateRelation: (relationId, payload, opts = {}) =>
    client.patch(SCHEMA_PATHS.relationById(relationId), payload, {
      ...opts,
      validateData: (d) => Boolean(d && typeof d === 'object'),
    }),

  deleteRelation: (relationId, opts = {}) => client.delete(SCHEMA_PATHS.relationById(relationId), opts),
};

export default schemaApi;
