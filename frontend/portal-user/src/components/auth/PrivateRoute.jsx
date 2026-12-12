import React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../store/authStore';
import { sanitizeNextPath } from '../../api/client';

export default function PrivateRoute({ children }) {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen" role="status">
        <div className="animate-spin rounded-full h-12 w-12 border-t-2 border-b-2 border-[#C4622D]" />
      </div>
    );
  }

  if (!isAuthenticated) {
    const requested = `${location.pathname || '/'}${location.search || ''}`;
    const safeNext = sanitizeNextPath(requested, '/app/dashboard');
    return <Navigate to={`/login?next=${encodeURIComponent(safeNext)}`} replace />;
  }

  return children;
}
