import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { list as apiList } from '../api';
import { useRuntime } from '../RuntimeContext';
import { asArray, asText, sanitizeStyle } from '../safe';

const DEFAULT_LIMIT = 50;
const MAX_AUTO_COLS = 5;
const MAX_TEXT_LEN = 80;
const TECH_FIELDS = new Set(['id', 'created_at', 'updated_at']);

function formatCellValue(value, fieldType) {
  if (value === null || value === undefined) {
    return { text: '—', full: null };
  }
  if (typeof value === 'boolean' || fieldType === 'boolean') {
    return { text: value ? 'Oui' : 'Non', full: null };
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    return { text: new Intl.NumberFormat('fr-FR').format(value), full: null };
  }
  if ((fieldType === 'date' || fieldType === 'datetime') && typeof value === 'string') {
    const parsed = new Date(value);
    if (!Number.isNaN(parsed.getTime())) {
      const opts =
        fieldType === 'datetime'
          ? { dateStyle: 'short', timeStyle: 'short' }
          : { dateStyle: 'short' };
      return { text: new Intl.DateTimeFormat('fr-FR', opts).format(parsed), full: null };
    }
  }
  const str = typeof value === 'object' ? JSON.stringify(value) : String(value);
  if (str.length > MAX_TEXT_LEN) {
    return { text: `${str.slice(0, MAX_TEXT_LEN)}…`, full: str };
  }
  return { text: str, full: null };
}

function resolveColumns(config, connectedObj) {
  const schemaFields = asArray(connectedObj?.fields);
  const typeByName = Object.fromEntries(schemaFields.map((f) => [f.name, f.type]));
  const rawCols = asArray(config?.columns);

  const objectCols = rawCols
    .filter((c) => c && typeof c === 'object' && typeof c.field === 'string' && c.field.trim())
    .map((c) => ({
      field: c.field.trim(),
      label: asText(c.label || c.field, c.field),
      type: typeByName[c.field.trim()] || 'text',
    }));

  if (objectCols.length > 0) {
    return { columns: objectCols, extraCount: 0 };
  }

  const nonTech = schemaFields.filter((f) => !TECH_FIELDS.has(f.name));
  const visible = nonTech.slice(0, MAX_AUTO_COLS).map((f) => ({
    field: f.name,
    label: asText(f.label || f.name, f.name),
    type: f.type || 'text',
  }));
  const extraCount = Math.max(0, nonTech.length - MAX_AUTO_COLS);
  return { columns: visible, extraCount };
}

export default function DataTableSection({ section }) {
  const { configStatus, refreshKey } = useRuntime();
  const config = section?.config || {};
  const title = asText(config.title || section?.title, '');
  const style = sanitizeStyle(section?.styles || config.styles);
  const connected =
    section?.connected_to && typeof section.connected_to === 'object' ? section.connected_to : null;
  const tableName = connected?.table || (typeof section?.connected_to === 'string' ? section.connected_to : '') || asText(config.table, '');
  const isMissingTable = Boolean(connected?.missing);
  const limit = typeof config.limit === 'number' && config.limit >= 1 && config.limit <= 200 ? config.limit : DEFAULT_LIMIT;

  const { columns, extraCount } = resolveColumns(config, connected);
  const [offset, setOffset] = useState(0);
  const [state, setState] = useState({ status: 'idle', items: [], total: 0, error: null, unauthorized: false });
  const reqIdRef = useRef(0);

  const fetchRows = useCallback(async () => {
    if (!tableName || isMissingTable || configStatus !== 'ready') {
      return;
    }
    const reqId = ++reqIdRef.current;
    setState((prev) => ({ ...prev, status: 'loading', error: null, unauthorized: false }));
    try {
      const data = await apiList(tableName, { limit, offset });
      if (reqId !== reqIdRef.current) {
        return;
      }
      setState({ status: 'success', items: data.items, total: data.total, error: null, unauthorized: false });
    } catch (err) {
      if (reqId !== reqIdRef.current) {
        return;
      }
      if (err?.status === 401) {
        setState({ status: 'error', items: [], total: 0, error: 'Connexion requise', unauthorized: true });
      } else {
        setState({
          status: 'error',
          items: [],
          total: 0,
          error: err?.message || 'Erreur lors du chargement des données',
          unauthorized: false,
        });
      }
    }
  }, [tableName, isMissingTable, configStatus, limit, offset]);

  useEffect(() => {
    fetchRows();
  }, [fetchRows, refreshKey]);

  const showPagination = state.status === 'success' && state.total > limit;
  const hasPrev = offset > 0;
  const hasNext = offset + limit < state.total;

  return (
    <div className="rt-container">
      <section className="rt-card" style={style}>
        {title ? (
          <h2 className="rt-section-title">
            {title}
            {extraCount > 0 ? <span className="rt-badge">{`+${extraCount} colonnes`}</span> : null}
          </h2>
        ) : null}

        {isMissingTable ? (
          <div className="rt-notice" role="status">
            {`Table « ${tableName} » introuvable dans le schéma.`}
          </div>
        ) : !tableName ? (
          <div className="rt-notice">Aucune table connectée.</div>
        ) : state.unauthorized ? (
          <div className="rt-notice" role="alert">
            Connexion requise — <Link to="/login">Se connecter</Link>
          </div>
        ) : state.status === 'error' ? (
          <div className="rt-banner-error" role="alert">
            <span>{state.error}</span>{' '}
            <button type="button" className="rt-btn" onClick={fetchRows}>
              Réessayer
            </button>
          </div>
        ) : state.status === 'loading' ? (
          <p className="rt-muted">Chargement...</p>
        ) : (
          <div className="rt-table-wrap">
            <table className="rt-table">
              <thead>
                <tr>
                  {columns.map((col, idx) => (
                    <th key={idx}>{col.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {state.items.length === 0 ? (
                  <tr>
                    <td colSpan={Math.max(columns.length, 1)} className="rt-muted">
                      Aucune donnée
                    </td>
                  </tr>
                ) : (
                  state.items.map((row, rIdx) => (
                    <tr key={row?.id || rIdx}>
                      {columns.map((col, cIdx) => {
                        const formatted = formatCellValue(row?.[col.field], col.type);
                        return (
                          <td key={cIdx} title={formatted.full || undefined}>
                            {formatted.text}
                          </td>
                        );
                      })}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
            {showPagination ? (
              <div className="rt-pagination">
                <button
                  type="button"
                  className="rt-btn"
                  disabled={!hasPrev}
                  onClick={() => setOffset((o) => Math.max(0, o - limit))}
                >
                  Précédent
                </button>
                <span className="rt-muted">{`${offset + 1}–${Math.min(offset + limit, state.total)} sur ${state.total}`}</span>
                <button
                  type="button"
                  className="rt-btn"
                  disabled={!hasNext}
                  onClick={() => setOffset((o) => o + limit)}
                >
                  Suivant
                </button>
              </div>
            ) : null}
          </div>
        )}
      </section>
    </div>
  );
}
