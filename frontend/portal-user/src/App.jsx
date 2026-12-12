import React from 'react';
import './styles/App.css';
import AppRouter from './router';
import { AuthProvider } from './store/authStore';
import { ProjectProvider } from './store/projectStore';
import { ToastProvider } from './context/ToastContext';
import ErrorBoundary from './components/common/ErrorBoundary';

function App() {
  return (
    <ErrorBoundary>
      <ToastProvider>
        <AuthProvider>
          <ProjectProvider>
            <AppRouter />
          </ProjectProvider>
        </AuthProvider>
      </ToastProvider>
    </ErrorBoundary>
  );
}

export default App;
