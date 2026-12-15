import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { api, login as apiLogin, logout as apiLogout, noteSignedOutForInactivity } from '../api/client';
import { clearIdleTracking, useIdleLogout } from './idleTimeout';
import type { ModuleKey, User } from '../types';
import {
  canRead as moduleCanRead,
  canWrite as moduleCanWrite,
  isAdmin as roleIsAdmin,
  isItAdmin as departmentIsItAdmin,
  canHandlePhotoEvidence as userCanHandlePhotoEvidence,
  canManagePhotoRules as userCanManagePhotoRules,
} from './access';

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  refresh: (opts?: { silent?: boolean }) => Promise<void>;
  isAdmin: boolean;
  isItAdmin: boolean;
  canHandlePhotoEvidence: boolean;
  canManagePhotoRules: boolean;
  canRead: (module: ModuleKey) => boolean;
  canWrite: (module: ModuleKey) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async (opts?: { silent?: boolean }) => {
    const silent = opts?.silent === true;
    const token = localStorage.getItem('token');
    if (!token) {
      setUser(null);
      if (!silent) setLoading(false);
      return;
    }
    try {
      const me = await api<User>('/api/auth/me');
      setUser(me);
    } catch {
      if (silent) return;
      setUser(null);
      localStorage.removeItem('token');
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(
    async (email: string, password: string) => {
      await apiLogin(email, password);
      clearIdleTracking();
      await refresh();
    },
    [refresh],
  );

  const logout = useCallback(() => {
    void apiLogout();
    clearIdleTracking();
    setUser(null);
  }, []);

  const signOutForInactivity = useCallback(() => {
    noteSignedOutForInactivity();
    void apiLogout();
    clearIdleTracking();
    setUser(null);
    if (!window.location.pathname.includes('/login')) window.location.href = '/login';
  }, []);

  useIdleLogout(user !== null, signOutForInactivity);

  const value = useMemo(
    () => ({
      user,
      loading,
      login,
      logout,
      refresh,
      isAdmin: roleIsAdmin(user),
      isItAdmin: departmentIsItAdmin(user),
      canHandlePhotoEvidence: userCanHandlePhotoEvidence(user),
      canManagePhotoRules: userCanManagePhotoRules(user),
      canRead: (module: ModuleKey) => moduleCanRead(user, module),
      canWrite: (module: ModuleKey) => moduleCanWrite(user, module),
    }),
    [user, loading, login, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
