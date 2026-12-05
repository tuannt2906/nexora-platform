import { useQuery } from '@tanstack/react-query';
import { createContext, useContext, useMemo, type ReactNode } from 'react';
import { useSession } from './context';
import type { MeOut, Permission } from './types';
import { errorMessage } from '../components/errors';

interface Auth {
  me: MeOut;
  /** True when the signed-in principal's role grants `permission`. */
  can: (permission: Permission) => boolean;
}

const AuthContext = createContext<Auth | null>(null);

/** Loads GET /auth/me once per session and exposes the caller's permissions to the tree. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const { api } = useSession();
  const query = useQuery({ queryKey: ['me'], queryFn: api.me });
  const me = query.data;
  const auth = useMemo<Auth | null>(() => {
    if (!me) return null;
    const granted = new Set<string>(me.permissions);
    return { me, can: (permission) => granted.has(permission) };
  }, [me]);

  if (query.isPending) {
    return (
      <p role="status" className="muted center">
        Loading…
      </p>
    );
  }
  if (query.isError || !auth) {
    return (
      <div role="alert" className="alert alert-error center">
        <strong>Cannot load your profile.</strong> {errorMessage(query.error)}{' '}
        <button type="button" onClick={() => void query.refetch()}>
          Retry
        </button>
      </div>
    );
  }
  return <AuthContext.Provider value={auth}>{children}</AuthContext.Provider>;
}

export function useAuth(): Auth {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}

export function Forbidden({ permission }: { permission: Permission }) {
  const { me } = useAuth();
  return (
    <div role="alert" className="alert alert-error">
      <h1>Not allowed</h1>
      <p>
        Your role (<strong>{me.role}</strong>) does not include the permission{' '}
        <code>{permission}</code> needed for this page.
      </p>
    </div>
  );
}

/** Route guard: renders `children` only if the caller holds `permission`. */
export function RequirePermission({
  permission,
  children,
}: {
  permission: Permission;
  children: ReactNode;
}) {
  const { can } = useAuth();
  return can(permission) ? <>{children}</> : <Forbidden permission={permission} />;
}
