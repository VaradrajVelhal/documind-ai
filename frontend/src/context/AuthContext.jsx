import { createContext, useCallback, useContext, useMemo, useState } from 'react';
import {
  clearStoredCredentials,
  getStoredCredentials,
  setStoredCredentials,
} from '../api/client';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [credentials, setCredentials] = useState(() => getStoredCredentials());

  const login = useCallback((username, password) => {
    const cleanUser = username.trim();
    setStoredCredentials(cleanUser, password);
    setCredentials({ username: cleanUser, password });
  }, []);

  const logout = useCallback(() => {
    clearStoredCredentials();
    setCredentials(null);
  }, []);

  const value = useMemo(
    () => ({
      username: credentials?.username || '',
      isAuthenticated: Boolean(credentials?.username && credentials?.password),
      login,
      logout,
    }),
    [credentials, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return ctx;
}
