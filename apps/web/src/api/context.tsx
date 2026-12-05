import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createContext, useContext, useMemo, useState, type ReactNode } from 'react';
import { createApiClient, type ApiClient } from './client';
import { clearToken, readToken, writeToken } from './token';

interface Session {
  token: string | null;
  api: ApiClient;
  /** Exchanges credentials for a session token; throws ApiError(401) when they are wrong. */
  loginWithPassword: (username: string, password: string) => Promise<void>;
  /** Verifies a service token via /auth/me before accepting it; throws ApiError when rejected. */
  loginWithToken: (token: string) => Promise<void>;
  /** Revokes the session on the server (best effort) and forgets the token locally. */
  logout: () => Promise<void>;
}

const SessionContext = createContext<Session | null>(null);

export function SessionProvider({
  children,
  fetchImpl,
}: {
  children: ReactNode;
  fetchImpl?: typeof fetch;
}) {
  const [token, setToken] = useState<string | null>(() => readToken());
  const [queryClient] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 5_000 } } }),
  );

  const session = useMemo<Session>(() => {
    const extra = fetchImpl ? { fetchImpl } : {};
    const forget = () => {
      clearToken();
      setToken(null);
      queryClient.clear();
    };
    // any 401 on an authenticated call means the session is gone: back to the login screen
    const api = createApiClient({ getToken: readToken, onUnauthorized: forget, ...extra });
    const accept = (candidate: string) => {
      writeToken(candidate);
      setToken(candidate);
    };
    return {
      token,
      api,
      loginWithPassword: async (username, password) => {
        const anonymous = createApiClient({ getToken: () => null, ...extra });
        accept((await anonymous.login(username, password)).token);
      },
      loginWithToken: async (candidate) => {
        await createApiClient({ getToken: () => candidate, ...extra }).me();
        accept(candidate);
      },
      logout: async () => {
        try {
          await api.logout(); // service tokens answer 422: they are revoked in Administration
        } catch {
          /* the local session is dropped regardless */
        }
        forget();
      },
    };
  }, [token, queryClient, fetchImpl]);

  return (
    <QueryClientProvider client={queryClient}>
      <SessionContext.Provider value={session}>{children}</SessionContext.Provider>
    </QueryClientProvider>
  );
}

export function useSession(): Session {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error('useSession must be used inside <SessionProvider>');
  return ctx;
}
