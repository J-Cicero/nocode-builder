import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import siteConfig from '../site.config.json';
import {
  clearToken,
  configureApi,
  getToken,
  loadRuntimeConfig,
  login as apiLogin,
  logout as apiLogout,
  me as apiMe,
  onAuthExpired,
  register as apiRegister,
} from './api';

const RuntimeContext = createContext({
  configStatus: 'ready',
  configError: null,
  user: null,
  isAuthenticated: false,
  refreshKey: 0,
  triggerRefresh: () => {},
  loginUser: async () => {},
  registerUser: async () => {},
  logoutUser: () => {},
});

export function useRuntime() {
  return useContext(RuntimeContext);
}

export function RuntimeProvider({ children, initialConfig = null }) {
  const storageKey = `enoc_token_${siteConfig?.slug || 'app'}`;
  const [configStatus, setConfigStatus] = useState(
    initialConfig ? (initialConfig.ok ? 'ready' : 'invalid') : 'loading'
  );
  const [configError, setConfigError] = useState(
    initialConfig && !initialConfig.ok ? initialConfig.error || "URL de l'API invalide ou absente" : null
  );
  const [user, setUser] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const navigate = useNavigate();
  const location = useLocation();

  const initOk = initialConfig ? Boolean(initialConfig.ok) : null;
  const initUrl = initialConfig?.apiUrl ?? null;
  const initErr = initialConfig?.error ?? null;

  useEffect(() => {
    let active = true;
    async function init() {
      if (initOk !== null) {
        if (initOk) {
          configureApi({ apiUrl: initUrl, storageKey });
          setConfigStatus('ready');
          setConfigError(null);
        } else {
          configureApi({ apiUrl: '', storageKey });
          setConfigStatus('invalid');
          setConfigError(initErr || "URL de l'API invalide ou absente");
          return;
        }
      } else {
        const res = await loadRuntimeConfig(storageKey);
        if (!active) return;
        if (!res.ok) {
          setConfigStatus('invalid');
          setConfigError(res.error);
          return;
        }
        setConfigStatus('ready');
        setConfigError(null);
      }

      if (getToken()) {
        try {
          const profile = await apiMe();
          if (active) {
            setUser(profile);
          }
        } catch {
          if (active) {
            clearToken();
            setUser(null);
          }
        }
      }
    }

    init();
    return () => {
      active = false;
    };
  }, [initOk, initUrl, initErr, storageKey]);

  useEffect(() => {
    return onAuthExpired(() => {
      setUser(null);
      const currentPath = location.pathname || '/';
      if (currentPath !== '/login' && currentPath !== '/register') {
        navigate('/login', { replace: true, state: { from: currentPath } });
      }
    });
  }, [location.pathname, navigate]);

  const triggerRefresh = useCallback(() => {
    setRefreshKey((k) => k + 1);
  }, []);

  const loginUser = useCallback(async ({ email, password }) => {
    await apiLogin({ email, password });
    const profile = await apiMe();
    setUser(profile);
    return profile;
  }, []);

  const registerUser = useCallback(async ({ email, password }) => {
    return apiRegister({ email, password });
  }, []);

  const logoutUser = useCallback(() => {
    apiLogout();
    setUser(null);
    navigate('/login');
  }, [navigate]);

  const value = {
    configStatus,
    configError,
    user,
    isAuthenticated: Boolean(user || getToken()),
    refreshKey,
    triggerRefresh,
    loginUser,
    registerUser,
    logoutUser,
  };

  return (
    <RuntimeContext.Provider value={value}>
      {configStatus === 'invalid' ? (
        <div className="rt-banner-error" role="alert">
          {configError || "URL de l'API invalide ou absente"}
        </div>
      ) : null}
      {children}
    </RuntimeContext.Provider>
  );
}
