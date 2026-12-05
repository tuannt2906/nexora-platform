import { Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider, RequirePermission } from './api/auth';
import { useSession } from './api/context';
import { Layout } from './components/Layout';
import { LoginScreen } from './components/LoginScreen';
import { Account } from './pages/Account';
import { Adapters } from './pages/Adapters';
import { Audit } from './pages/Audit';
import { Catalog } from './pages/Catalog';
import { Connections } from './pages/Connections';
import { JobDetail } from './pages/JobDetail';
import { Jobs } from './pages/Jobs';
import { Modules } from './pages/Modules';
import { Overview } from './pages/Overview';
import { Tokens } from './pages/Tokens';
import { Users } from './pages/Users';

export function App() {
  const { token } = useSession();
  if (!token) return <LoginScreen />;
  return (
    <AuthProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Overview />} />
          <Route path="modules" element={<Modules />} />
          <Route path="adapters" element={<Adapters />} />
          <Route
            path="connections"
            element={
              <RequirePermission permission="connections:read">
                <Connections />
              </RequirePermission>
            }
          />
          <Route
            path="catalog"
            element={
              <RequirePermission permission="catalog:read">
                <Catalog />
              </RequirePermission>
            }
          />
          <Route
            path="jobs"
            element={
              <RequirePermission permission="jobs:read">
                <Jobs />
              </RequirePermission>
            }
          />
          <Route
            path="jobs/:id"
            element={
              <RequirePermission permission="jobs:read">
                <JobDetail />
              </RequirePermission>
            }
          />
          <Route
            path="audit"
            element={
              <RequirePermission permission="audit:read">
                <Audit />
              </RequirePermission>
            }
          />
          <Route
            path="admin/users"
            element={
              <RequirePermission permission="users:manage">
                <Users />
              </RequirePermission>
            }
          />
          <Route
            path="admin/tokens"
            element={
              <RequirePermission permission="tokens:manage">
                <Tokens />
              </RequirePermission>
            }
          />
          <Route path="account" element={<Account />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </AuthProvider>
  );
}
