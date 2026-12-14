import { useCallback, useMemo, useState } from 'react';
import authService from '../services/authService';
import { AuthContext } from './auth-context';

/**
 * AuthProvider - session state for the whole app.
 * The session is restored synchronously from localStorage, so protected pages never flash a login redirect.
 */
function readSession() {
  try {
    const token = authService.getToken();
    const user = authService.getCurrentUser();
    if (token && user) return { token, user };
  } catch {
    authService.logout();
  }
  return { token: null, user: null };
}

export function AuthProvider({ children }) {
  const [session, setSession] = useState(readSession);

  const login = useCallback(async (email, password) => {
    const next = await authService.login(email, password);
    setSession(next);
    return next.user;
  }, []);

  const register = useCallback(async (data) => {
    const next = await authService.register(data);
    setSession(next);
    return next.user;
  }, []);

  const logout = useCallback(() => {
    authService.logout();
    setSession({ token: null, user: null });
  }, []);

  const value = useMemo(
    () => ({
      user: session.user,
      token: session.token,
      isAuthenticated: Boolean(session.user && session.token),
      userRole: session.user?.role || null,
      loading: false,
      login,
      register,
      logout,
    }),
    [session, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
