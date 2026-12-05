import { NavLink, Outlet } from 'react-router-dom';
import { useAuth } from '../api/auth';
import { useSession } from '../api/context';
import type { Permission } from '../api/types';

interface NavItem {
  to: string;
  label: string;
  end?: boolean;
  permission?: Permission;
}

const LINKS: NavItem[] = [
  { to: '/', label: 'Overview', end: true },
  { to: '/modules', label: 'Modules' },
  { to: '/adapters', label: 'Adapters' },
  { to: '/connections', label: 'Connections', permission: 'connections:read' },
  { to: '/catalog', label: 'Catalog', permission: 'catalog:read' },
  { to: '/jobs', label: 'Jobs', permission: 'jobs:read' },
  { to: '/audit', label: 'Audit log', permission: 'audit:read' },
  { to: '/admin/users', label: 'Users', permission: 'users:manage' },
  { to: '/admin/tokens', label: 'API tokens', permission: 'tokens:manage' },
];

export function Layout() {
  const { logout } = useSession();
  const { me, can } = useAuth();
  const visible = LINKS.filter((l) => l.permission === undefined || can(l.permission));
  return (
    <div className="shell">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <header className="topbar">
        <span className="brand">NEXORA</span>
        <nav aria-label="Primary">
          <ul>
            {visible.map((l) => (
              <li key={l.to}>
                <NavLink to={l.to} end={l.end ?? false}>
                  {l.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <span className="whoami">
          <NavLink to="/account" aria-label="My account">
            {me.username ?? me.subject}
          </NavLink>{' '}
          <span className="badge badge-role" title="Your role">
            {me.role}
          </span>
        </span>
        <button type="button" onClick={() => void logout()}>
          Sign out
        </button>
      </header>
      <main id="main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
