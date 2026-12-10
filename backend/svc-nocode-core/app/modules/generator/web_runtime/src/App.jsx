import React from 'react';
import { HashRouter, Route, Routes } from 'react-router-dom';
import siteConfig from './site.config.json';
import { pages } from './pages/index.js';
import NotFound from './NotFound';
import LoginPage from './runtime/LoginPage';
import RegisterPage from './runtime/RegisterPage';
import { RuntimeProvider } from './runtime/RuntimeContext';
import { buildThemeStyle } from './runtime/safe';
import './runtime/theme.css';

export function AppRoutes({ initialConfig = null } = {}) {
  const themeStyle = buildThemeStyle(siteConfig?.theme);
  return (
    <RuntimeProvider initialConfig={initialConfig}>
      <div className="rt-app" style={themeStyle}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          {pages.map(({ path, Component }, idx) => (
            <Route key={idx} path={path} element={<Component />} />
          ))}
          <Route path="*" element={<NotFound />} />
        </Routes>
      </div>
    </RuntimeProvider>
  );
}

export default function App() {
  return (
    <HashRouter>
      <AppRoutes />
    </HashRouter>
  );
}
