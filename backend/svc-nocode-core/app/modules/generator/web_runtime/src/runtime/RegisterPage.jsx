import React, { useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useRuntime } from './RuntimeContext';

export default function RegisterPage() {
  const { registerUser, configStatus } = useRuntime();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});
  const submittingRef = useRef(false);

  async function handleSubmit(event) {
    event.preventDefault();
    if (submittingRef.current || configStatus !== 'ready') {
      return;
    }
    submittingRef.current = true;
    setSubmitting(true);
    setErrorMessage('');
    setFieldErrors({});
    try {
      await registerUser({ email, password });
      navigate('/login', { replace: true });
    } catch (err) {
      setFieldErrors(err?.fieldErrors || {});
      setErrorMessage(err?.message || "Impossible de créer le compte");
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  return (
    <main className="rt-container">
      <section className="rt-card rt-auth-card">
        <h1 className="rt-section-title">Inscription</h1>
        {errorMessage ? (
          <div className="rt-banner-error" role="alert">
            {errorMessage}
          </div>
        ) : null}
        <form className="rt-form" onSubmit={handleSubmit}>
          <div className="rt-field">
            <label htmlFor="register-email">Email</label>
            <input
              id="register-email"
              name="email"
              type="email"
              autoComplete="email"
              required
              disabled={submitting || configStatus !== 'ready'}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="rt-input"
            />
            {fieldErrors.email ? <span className="rt-field-error">{fieldErrors.email}</span> : null}
          </div>
          <div className="rt-field">
            <label htmlFor="register-password">Mot de passe (8 caractères minimum)</label>
            <input
              id="register-password"
              name="password"
              type="password"
              autoComplete="new-password"
              required
              minLength={8}
              disabled={submitting || configStatus !== 'ready'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="rt-input"
            />
            {fieldErrors.password ? <span className="rt-field-error">{fieldErrors.password}</span> : null}
          </div>
          <button
            type="submit"
            className="rt-btn"
            disabled={submitting || configStatus !== 'ready'}
          >
            {submitting ? 'Inscription...' : "S'inscrire"}
          </button>
        </form>
        <p className="rt-muted">
          Déjà inscrit ? <Link to="/login">Se connecter</Link>
        </p>
      </section>
    </main>
  );
}
