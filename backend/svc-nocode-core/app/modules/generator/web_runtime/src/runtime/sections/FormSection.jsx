import React, { useRef, useState } from 'react';
import { create as apiCreate } from '../api';
import { useRuntime } from '../RuntimeContext';
import { asArray, asText, sanitizeStyle } from '../safe';

function mapInputType(fieldType) {
  switch ((fieldType || 'text').toLowerCase()) {
    case 'number':
      return 'number';
    case 'boolean':
      return 'checkbox';
    case 'date':
      return 'date';
    case 'datetime':
      return 'datetime-local';
    case 'email':
      return 'email';
    case 'url':
      return 'url';
    default:
      return 'text';
  }
}

function buildTypedPayload(fields, values) {
  const payload = {};
  for (const field of fields) {
    const name = field.name;
    const ftype = (field.type || 'text').toLowerCase();
    const raw = values[name];

    if (ftype === 'boolean') {
      payload[name] = Boolean(raw);
    } else if (ftype === 'number') {
      if (raw === '' || raw === undefined || raw === null) {
        if (!field.required) {
          payload[name] = null;
        }
      } else {
        const num = Number(raw);
        payload[name] = Number.isNaN(num) ? raw : num;
      }
    } else if (ftype === 'date' || ftype === 'datetime') {
      if (raw === '' || raw === undefined || raw === null) {
        if (!field.required) {
          payload[name] = null;
        }
      } else {
        payload[name] = String(raw);
      }
    } else {
      if (raw === '' || raw === undefined || raw === null) {
        if (!field.required) {
          payload[name] = null;
        } else {
          payload[name] = '';
        }
      } else {
        payload[name] = String(raw);
      }
    }
  }
  return payload;
}

export default function FormSection({ section }) {
  const { configStatus, triggerRefresh } = useRuntime();
  const config = section?.config || {};
  const title = asText(config.title || section?.title, '');
  const submitLabel = asText(config.submit_label || config.button_text, 'Enregistrer');
  const style = sanitizeStyle(section?.styles || config.styles);
  const connected =
    section?.connected_to && typeof section.connected_to === 'object' ? section.connected_to : null;
  const tableName =
    connected?.table ||
    (typeof section?.connected_to === 'string' ? section.connected_to : '') ||
    asText(config.table, '');
  const isMissingTable = Boolean(connected?.missing);
  const isConnected = Boolean(tableName && !isMissingTable);

  const rawFields = asArray(config.fields);
  const fields = rawFields.map((f, idx) => {
    const isObj = f && typeof f === 'object';
    return {
      name: asText(isObj ? f.name : f, `field_${idx}`),
      label: asText(isObj ? f.label || f.name : f, `Champ ${idx + 1}`),
      type: asText(isObj ? f.type : 'text', 'text'),
      placeholder: asText(isObj ? f.placeholder : '', ''),
      required: Boolean(isObj && f.required),
    };
  });

  const [values, setValues] = useState({});
  const [submitting, setSubmitting] = useState(false);
  const [successMsg, setSuccessMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});
  const submittingRef = useRef(false);

  async function handleSubmit(event) {
    event.preventDefault();
    if (!isConnected || configStatus !== 'ready' || submittingRef.current) {
      return;
    }
    submittingRef.current = true;
    setSubmitting(true);
    setSuccessMsg('');
    setErrorMsg('');
    setFieldErrors({});
    try {
      const payload = buildTypedPayload(fields, values);
      await apiCreate(tableName, payload);
      setValues({});
      setSuccessMsg('Enregistrement effectué avec succès.');
      triggerRefresh();
    } catch (err) {
      if (err?.status === 422 && err.fieldErrors) {
        setFieldErrors(err.fieldErrors);
        setErrorMsg(err.message || 'Veuillez corriger les erreurs ci-dessous.');
      } else {
        setErrorMsg(err?.message || "Erreur lors de l'enregistrement.");
      }
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  const disabledForm = !isConnected || submitting || configStatus !== 'ready';

  return (
    <div className="rt-container">
      <section className="rt-card" style={style}>
        {title ? <h2 className="rt-section-title">{title}</h2> : null}
        {isMissingTable ? (
          <div className="rt-notice" role="status">
            {`Table « ${tableName} » introuvable : formulaire désactivé.`}
          </div>
        ) : !tableName ? (
          <div className="rt-notice" role="status">
            Formulaire non connecté à une table : envoi désactivé.
          </div>
        ) : null}
        {successMsg ? (
          <div className="rt-banner-success" role="status">
            {successMsg}
          </div>
        ) : null}
        {errorMsg ? (
          <div className="rt-banner-error" role="alert">
            {errorMsg}
          </div>
        ) : null}
        <form className="rt-form" onSubmit={handleSubmit}>
          {fields.map((field, idx) => {
            const inputType = mapInputType(field.type);
            const inputId = `form-${tableName || 'static'}-${field.name}-${idx}`;
            const isCheck = inputType === 'checkbox';
            return (
              <div key={idx} className="rt-field">
                <label htmlFor={inputId}>
                  {field.label}
                  {field.required ? ' *' : ''}
                </label>
                {isCheck ? (
                  <input
                    id={inputId}
                    name={field.name}
                    type="checkbox"
                    checked={Boolean(values[field.name])}
                    disabled={disabledForm}
                    onChange={(e) => setValues((prev) => ({ ...prev, [field.name]: e.target.checked }))}
                  />
                ) : (
                  <input
                    id={inputId}
                    name={field.name}
                    type={inputType}
                    step={inputType === 'number' ? 'any' : undefined}
                    placeholder={field.placeholder}
                    required={field.required}
                    value={values[field.name] ?? ''}
                    disabled={disabledForm}
                    className="rt-input"
                    onChange={(e) => setValues((prev) => ({ ...prev, [field.name]: e.target.value }))}
                  />
                )}
                {fieldErrors[field.name] ? (
                  <span className="rt-field-error">{fieldErrors[field.name]}</span>
                ) : null}
              </div>
            );
          })}
          <div>
            <button type="submit" className="rt-btn" disabled={disabledForm}>
              {submitting ? 'Envoi...' : submitLabel}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
