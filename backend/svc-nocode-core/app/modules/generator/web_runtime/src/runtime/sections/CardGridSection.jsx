import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { list as apiList } from '../api';
import { useRuntime } from '../RuntimeContext';
import { asArray, asText, sanitizeStyle } from '../safe';

function sanitizeImageUrl(raw) {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const u = new URL(trimmed);
    if (u.protocol === 'http:' || u.protocol === 'https:') {
      return u.toString();
    }
  } catch {
    return null;
  }
  return null;
}

function formatCardVal(val) {
  if (val === null || val === undefined) return '—';
  if (typeof val === 'boolean') return val ? 'Oui' : 'Non';
  if (typeof val === 'number' && Number.isFinite(val)) {
    return new Intl.NumberFormat('fr-FR').format(val);
  }
  return typeof val === 'object' ? JSON.stringify(val) : String(val);
}

export default function CardGridSection({ section }) {
  const { configStatus, refreshKey } = useRuntime();
  const config = section?.config || {};
  const title = asText(config.title || section?.title, '');
  const staticCards = asArray(config.cards);
  const style = sanitizeStyle(section?.styles || config.styles);
  const connected =
    section?.connected_to && typeof section.connected_to === 'object' ? section.connected_to : null;
  const tableName =
    connected?.table ||
    (typeof section?.connected_to === 'string' ? section.connected_to : '') ||
    asText(config.table, '');
  const isMissingTable = Boolean(connected?.missing);

  const schemaFields = asArray(connected?.fields);
  const rawCardFields = asArray(config.card_fields).filter((f) => typeof f === 'string' && f.trim());
  const mappedFields =
    rawCardFields.length > 0
      ? rawCardFields
      : schemaFields.slice(0, 3).map((f) => f.name);

  const [state, setState] = useState({ status: 'idle', items: [], error: null, unauthorized: false });
  const reqIdRef = useRef(0);

  const fetchCards = useCallback(async () => {
    if (!tableName || isMissingTable || configStatus !== 'ready') {
      return;
    }
    const reqId = ++reqIdRef.current;
    setState((prev) => ({ ...prev, status: 'loading', error: null, unauthorized: false }));
    try {
      const data = await apiList(tableName, { limit: 50, offset: 0 });
      if (reqId !== reqIdRef.current) return;
      setState({ status: 'success', items: data.items, error: null, unauthorized: false });
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      if (err?.status === 401) {
        setState({ status: 'error', items: [], error: 'Connexion requise', unauthorized: true });
      } else {
        setState({
          status: 'error',
          items: [],
          error: err?.message || 'Erreur lors du chargement',
          unauthorized: false,
        });
      }
    }
  }, [tableName, isMissingTable, configStatus]);

  useEffect(() => {
    fetchCards();
  }, [fetchCards, refreshKey]);

  return (
    <div className="rt-container">
      <section style={style}>
        {title ? <h2 className="rt-section-title">{title}</h2> : null}
        {isMissingTable ? (
          <div className="rt-notice" role="status">
            {`Table « ${tableName} » introuvable dans le schéma.`}
          </div>
        ) : tableName ? (
          state.unauthorized ? (
            <div className="rt-notice" role="alert">
              Connexion requise — <Link to="/login">Se connecter</Link>
            </div>
          ) : state.status === 'error' ? (
            <div className="rt-banner-error" role="alert">
              <span>{state.error}</span>{' '}
              <button type="button" className="rt-btn" onClick={fetchCards}>
                Réessayer
              </button>
            </div>
          ) : state.status === 'loading' ? (
            <p className="rt-muted">Chargement...</p>
          ) : state.items.length === 0 ? (
            <div className="rt-card">
              <p className="rt-muted">Aucune donnée</p>
            </div>
          ) : (
            <div className="rt-cards-grid">
              {state.items.map((row, idx) => {
                const imgField = mappedFields.find((f) => /image|img|photo|avatar|cover/i.test(f));
                const imgUrl = imgField ? sanitizeImageUrl(row?.[imgField]) : null;
                const textFields = mappedFields.filter((f) => f !== imgField);
                const headField = textFields[0];
                const bodyFields = textFields.slice(1);
                return (
                  <article key={row?.id || idx} className="rt-card">
                    {imgUrl ? <img src={imgUrl} alt="" className="rt-card-img" /> : null}
                    {headField ? <h3>{formatCardVal(row?.[headField])}</h3> : null}
                    {bodyFields.map((bf) => (
                      <p key={bf} className="rt-muted">
                        {formatCardVal(row?.[bf])}
                      </p>
                    ))}
                  </article>
                );
              })}
            </div>
          )
        ) : staticCards.length > 0 ? (
          <div className="rt-cards-grid">
            {staticCards.map((card, idx) => {
              const isObj = card && typeof card === 'object';
              const cardTitle = asText(isObj ? card.title || card.name : card, `Élément ${idx + 1}`);
              const description = isObj ? asText(card.description || card.subtitle, '') : '';
              return (
                <article key={idx} className="rt-card">
                  <h3>{cardTitle}</h3>
                  {description ? <p className="rt-muted">{description}</p> : null}
                </article>
              );
            })}
          </div>
        ) : (
          <div className="rt-card">
            <p className="rt-muted">Aucune donnée</p>
          </div>
        )}
      </section>
    </div>
  );
}
