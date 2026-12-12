import React, { createContext, useContext, useEffect, useState } from 'react';
import authApi from '../api/authApi';
import {
  ACCESS_TOKEN_KEY,
  clearTokens,
  formatApiError,
  getAccessToken,
  setTokens,
} from '../api/client';

const AuthContext = createContext();
const USER_KEY = 'authUser';

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    try {
      const storedUser = localStorage.getItem(USER_KEY);
      const storedToken = getAccessToken();
      if (storedUser && storedToken) {
        setUser(JSON.parse(storedUser));
        setToken(storedToken);
      } else if (storedToken) {
        setToken(storedToken);
      }
    } catch {
      localStorage.removeItem(USER_KEY);
      clearTokens();
      setError('Session locale invalide, veuillez vous reconnecter.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    const handleExpired = () => {
      setUser(null);
      setToken(null);
      try {
        localStorage.removeItem(USER_KEY);
      } catch (err) {
        setError(formatApiError(err));
      }
      clearTokens();
    };
    window.addEventListener('auth:expired', handleExpired);
    return () => window.removeEventListener('auth:expired', handleExpired);
  }, []);

  const persistSession = (userPayload, access, refresh) => {
    setUser(userPayload);
    setToken(access);
    try {
      localStorage.setItem(USER_KEY, JSON.stringify(userPayload));
    } catch (err) {
      setError(formatApiError(err));
    }
    setTokens(access, refresh);
  };

  const login = async (email, password) => {
    setIsLoading(true);
    setError(null);
    try {
      const { data } = await authApi.login(email, password);
      const profile = await authApi.me();
      const sessionUser = profile.data;
      persistSession(sessionUser, data.access_token, data.refresh_token);
      return { user: sessionUser, token: data.access_token };
    } catch (err) {
      const message = formatApiError(err);
      setError(message);
      throw err;
    } finally {
      setIsLoading(false);
    }
  };

  const register = async (payload) => {
    setIsLoading(true);
    setError(null);
    try {
      const cleaned = {
        ...payload,
        email: payload.email?.trim(),
        name: payload.name?.trim(),
        surname: payload.surname?.trim(),
        password: payload.password,
      };
      await authApi.register(cleaned);
      const loginRes = await authApi.login(cleaned.email, cleaned.password);
      const profile = await authApi.me();
      persistSession(profile.data, loginRes.data.access_token, loginRes.data.refresh_token);
      return { user: profile.data, token: loginRes.data.access_token };
    } catch (err) {
      const message = formatApiError(err);
      setError(message);
      throw err;
    } finally {
      setIsLoading(false);
    }
  };

  const logout = () => {
    setUser(null);
    setToken(null);
    try {
      localStorage.removeItem(USER_KEY);
    } catch (err) {
      setError(formatApiError(err));
    }
    authApi.logout();
  };

  const hasStoredToken = (() => {
    try {
      return Boolean(localStorage.getItem(ACCESS_TOKEN_KEY));
    } catch {
      return false;
    }
  })();

  const value = {
    user,
    token,
    error,
    isAuthenticated: Boolean(token || hasStoredToken),
    isLoading,
    login,
    register,
    logout,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within AuthProvider');
  }
  return context;
}
