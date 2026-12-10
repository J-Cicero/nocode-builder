import React, { useEffect, useState } from 'react';
import { list as apiList } from '../api';
import { useRuntime } from '../RuntimeContext';
import { asArray, asText, sanitizeStyle } from '../safe';

export default function StatsRowSection({ section }) {
  const { configStatus, refreshKey } = useRuntime();
  const config = section?.config || {};
  const title = asText(config.title || section?.title, '');
  const stats = asArray(config.stats);
  const style = sanitizeStyle(section?.styles || config.styles);
  const [counts, setCounts] = useState({});

  useEffect(() => {
    if (configStatus !== 'ready') return;
    let active = true;
    const countTables = Array.from(
      new Set(
        stats
          .filter((s) => s && typeof s === 'object' && s.metric === 'count' && typeof s.table === 'string')
          .map((s) => s.table)
      )
    );
    for (const tbl of countTables) {
      apiList(tbl, { limit: 1, offset: 0 })
        .then((res) => {
          if (active) {
            setCounts((prev) => ({ ...prev, [tbl]: res.total }));
          }
        })
        .catch(() => {
          if (active) {
            setCounts((prev) => ({ ...prev, [tbl]: '—' }));
          }
        });
    }
    return () => {
      active = false;
    };
  }, [configStatus, refreshKey, stats]);

  return (
    <div className="rt-container">
      <section style={style}>
        {title ? <h2 className="rt-section-title">{title}</h2> : null}
        <div className="rt-stats-grid">
          {stats.map((stat, idx) => {
            const isObj = stat && typeof stat === 'object';
            const label = asText(isObj ? stat.label : stat, `Indicateur ${idx + 1}`);
            const isCount = isObj && stat.metric === 'count' && typeof stat.table === 'string';
            const isSample = Boolean(isObj && stat.sample === true);
            let displayVal = '—';
            if (isCount) {
              const c = counts[stat.table];
              displayVal =
                typeof c === 'number' ? new Intl.NumberFormat('fr-FR').format(c) : '—';
            } else if (isObj && stat.value !== undefined && stat.value !== null) {
              displayVal = asText(stat.value, '—');
            }
            return (
              <div key={idx} className="rt-stat-card">
                <div className="rt-stat-label">
                  {label}
                  {isSample ? <span className="rt-badge">valeur d&apos;exemple</span> : null}
                </div>
                <div className="rt-stat-value">{displayVal}</div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
