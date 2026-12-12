import React, { useEffect } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate, useNavigate } from 'react-router-dom';
import PrivateRoute from './components/auth/PrivateRoute';
import ErrorBoundary from './components/common/ErrorBoundary';
import { useToast } from './context/ToastContext';
import { sanitizeNextPath } from './api/client';

// PUBLIC pages
import LandingPage from './pages/LandingPage';
import TemplatesPage from './pages/TemplatesPage';
import NotFoundPage from './pages/NotFoundPage';

// AUTH pages
import LoginPage from './pages/LoginPage';
import SignupPage from './pages/SignupPage';

// APP pages (protégées)
import DashboardPage from './pages/DashboardPage';
import EditorPage from './pages/EditorPage';
import PreviewPage from './pages/PreviewPage';
import SettingsPage from './pages/SettingsPage';

function AuthExpiryListener() {
  const navigate = useNavigate();
  const toast = useToast();

  useEffect(() => {
    const onExpired = (event) => {
      const next = sanitizeNextPath(event?.detail?.next, '/app/dashboard');
      toast.error('Session expirée');
      navigate(`/login?next=${encodeURIComponent(next)}`, { replace: true });
    };
    window.addEventListener('auth:expired', onExpired);
    return () => window.removeEventListener('auth:expired', onExpired);
  }, [navigate, toast]);

  return null;
}

function withBoundary(element) {
  return <ErrorBoundary>{element}</ErrorBoundary>;
}

export function AppRoutes() {
  return (
    <>
      <AuthExpiryListener />
      <Routes>
        {/* ====== PUBLIC ROUTES ====== */}
        <Route path="/" element={withBoundary(<LandingPage />)} />
        <Route path="/templates" element={withBoundary(<TemplatesPage />)} />

        {/* ====== AUTH ROUTES ====== */}
        <Route path="/login" element={withBoundary(<LoginPage />)} />
        <Route path="/auth/login" element={withBoundary(<LoginPage />)} />
        <Route path="/auth/signup" element={withBoundary(<SignupPage />)} />
        <Route path="/register" element={<Navigate to="/auth/signup" replace />} />

        {/* ====== PROTECTED APP ROUTES ====== */}
        <Route
          path="/app/dashboard"
          element={withBoundary(
            <PrivateRoute>
              <DashboardPage />
            </PrivateRoute>
          )}
        />
        <Route
          path="/app/editor/:projectId"
          element={withBoundary(
            <PrivateRoute>
              <EditorPage />
            </PrivateRoute>
          )}
        />
        <Route
          path="/app/data/:projectId"
          element={withBoundary(
            <PrivateRoute>
              <EditorPage />
            </PrivateRoute>
          )}
        />
        <Route
          path="/app/logic/:projectId"
          element={withBoundary(
            <PrivateRoute>
              <EditorPage />
            </PrivateRoute>
          )}
        />
        <Route
          path="/app/preview/:projectId"
          element={withBoundary(
            <PrivateRoute>
              <PreviewPage />
            </PrivateRoute>
          )}
        />
        <Route
          path="/app/settings"
          element={withBoundary(
            <PrivateRoute>
              <SettingsPage />
            </PrivateRoute>
          )}
        />

        {/* ====== REDIRECTS FOR REMOVED ROUTES ====== */}
        <Route path="/features" element={<Navigate to="/" replace />} />
        <Route path="/pricing" element={<Navigate to="/" replace />} />
        <Route path="/use-cases" element={<Navigate to="/" replace />} />
        <Route path="/blog" element={<Navigate to="/" replace />} />
        <Route path="/about" element={<Navigate to="/" replace />} />
        <Route path="/auth/register" element={<Navigate to="/auth/signup" replace />} />
        <Route path="/auth/register/personal" element={<Navigate to="/auth/signup" replace />} />
        <Route path="/auth/register/enterprise" element={<Navigate to="/auth/signup" replace />} />
        <Route path="/app/upgrade" element={<Navigate to="/app/dashboard" replace />} />
        <Route path="/app" element={<Navigate to="/app/dashboard" replace />} />

        {/* ====== 404 NOT FOUND ====== */}
        <Route path="*" element={withBoundary(<NotFoundPage />)} />
      </Routes>
    </>
  );
}

export default function AppRouter() {
  return (
    <Router>
      <AppRoutes />
    </Router>
  );
}
