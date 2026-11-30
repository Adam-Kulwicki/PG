import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  getStoredAccessToken,
  setStoredAccessToken,
  subscribeUnauthorized,
} from '../api/client';
import {
  authApi,
  type ChangePasswordPayload,
  type LoginPayload,
  type RegisterPayload,
} from '../api/services';
import type { UserProfile } from '../domain/types';
import { useToast } from './ToastContext';

interface AuthContextValue {
  user: UserProfile | null;
  isAuthenticated: boolean;
  isAdmin: boolean;
  isInitializing: boolean;
  login: (payload: LoginPayload) => Promise<UserProfile>;
  register: (payload: RegisterPayload) => Promise<UserProfile>;
  logout: () => Promise<void>;
  changePassword: (payload: ChangePasswordPayload) => Promise<void>;
  refreshProfile: () => Promise<UserProfile | null>;
  updateLocalBankroll: (newBankroll: number) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [isInitializing, setIsInitializing] = useState<boolean>(true);
  const queryClient = useQueryClient();
  const { showToast } = useToast();

  const clearSession = useCallback(() => {
    setStoredAccessToken(null);
    setUser(null);
    queryClient.removeQueries({ queryKey: ['myBets'] });
    queryClient.removeQueries({ queryKey: ['adminUserBets'] });
  }, [queryClient]);

  const refreshProfile = useCallback(async (): Promise<UserProfile | null> => {
    const token = getStoredAccessToken();
    if (!token) {
      setUser(null);
      return null;
    }
    try {
      const profile = await authApi.getMe();
      setUser(profile);
      return profile;
    } catch {
      clearSession();
      return null;
    }
  }, [clearSession]);

  useEffect(() => {
    let isMounted = true;
    async function hydrate() {
      const token = getStoredAccessToken();
      if (!token) {
        if (isMounted) {
          setIsInitializing(false);
        }
        return;
      }
      try {
        const profile = await authApi.getMe();
        if (isMounted) {
          setUser(profile);
        }
      } catch {
        setStoredAccessToken(null);
        if (isMounted) {
          setUser(null);
        }
      } finally {
        if (isMounted) {
          setIsInitializing(false);
        }
      }
    }
    void hydrate();
    return () => {
      isMounted = false;
    };
  }, []);

  useEffect(() => {
    return subscribeUnauthorized(() => {
      clearSession();
      showToast(
        'error',
        'Sesja wygasła',
        'Twój token JWT stracił ważność lub został unieważniony. Zaloguj się ponownie.'
      );
    });
  }, [clearSession, showToast]);

  const login = useCallback(
    async (payload: LoginPayload): Promise<UserProfile> => {
      const session = await authApi.login(payload);
      setStoredAccessToken(session.accessToken);
      setUser(session.user);
      void queryClient.invalidateQueries({ queryKey: ['myBets'] });
      return session.user;
    },
    [queryClient]
  );

  const register = useCallback(
    async (payload: RegisterPayload): Promise<UserProfile> => {
      const session = await authApi.register(payload);
      setStoredAccessToken(session.accessToken);
      setUser(session.user);
      void queryClient.invalidateQueries({ queryKey: ['usersLeaderboard'] });
      void queryClient.invalidateQueries({ queryKey: ['myBets'] });
      return session.user;
    },
    [queryClient]
  );

  const logout = useCallback(async (): Promise<void> => {
    try {
      if (getStoredAccessToken()) {
        await authApi.logout();
      }
    } catch {
      // Jeśli token był już unieważniony po stronie serwera, nadal czyścimy sesję lokalną.
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const changePassword = useCallback(
    async (payload: ChangePasswordPayload): Promise<void> => {
      await authApi.changePassword(payload);
      // Backend podbija token_version — wszystkie dotychczasowe tokeny są natychmiast nieważne.
      clearSession();
    },
    [clearSession]
  );

  const updateLocalBankroll = useCallback((newBankroll: number) => {
    setUser((prev) =>
      prev ? { ...prev, currentBankroll: newBankroll } : prev
    );
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isAuthenticated: user !== null,
      isAdmin: user?.role === 'ADMIN',
      isInitializing,
      login,
      register,
      logout,
      changePassword,
      refreshProfile,
      updateLocalBankroll,
    }),
    [
      user,
      isInitializing,
      login,
      register,
      logout,
      changePassword,
      refreshProfile,
      updateLocalBankroll,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth musi być wywołane wewnątrz AuthProvider');
  }
  return ctx;
}
