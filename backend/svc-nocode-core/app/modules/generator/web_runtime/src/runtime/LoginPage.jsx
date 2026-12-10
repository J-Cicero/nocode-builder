import React, { useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useRuntime } from './RuntimeContext';

export default function LoginPage() {
  const { loginUser, configStatus } = useRuntime();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});
  const submittingRef = useRef(false);

  const redirectTo = location.state?.from || '/';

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
      await loginUser({ email, password });
      navigate(redirectTo, { replace: true });
    } catch (err) {
      setFieldErrors(err?.fieldErrors || {});
      setErrorMessage(err?.message || 'Identifiants invalides');
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  return (
    <main className="rt-container">
      <section className="rt-card rt-auth-card">
        <h1 className="rt-section-title">Connexion</h1>
        {errorMessage ? (
          <div className="rt-banner-error" role="alert">
            {errorMessage}
          </div>
        ) : null}
        <form className="rt-form" onSubmit={handleSubmit}>
          <div className="rt-field">
            <label htmlFor="login-email">Email</label>
            <input
              id="login-email"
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
            <label htmlFor="login-password">Mot de passe</label>
            <input
              id="login-password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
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
            {submitting ? 'Connexion...' : 'Se connecter'}
          </button>
        </form>
        <p className="rt-muted">
          Pas encore de compte ? <Link to="/register">Créer un compte</Link>
        </p>
      </section>
    </main>
  );
}
