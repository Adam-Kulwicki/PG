import type { ReactNode } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { AppShell } from './components/layout/AppShell';
import { LoadingState } from './components/ui/Primitives';
import { useAuth } from './context/AuthContext';
import { AdminPanelPage } from './pages/AdminPanelPage';
import { AgentDetailPage } from './pages/AgentDetailPage';
import { AuthPage } from './pages/AuthPage';
import { LeaderboardsPage } from './pages/LeaderboardsPage';
import { MatchDetailPage } from './pages/MatchDetailPage';
import { MatchesPage } from './pages/MatchesPage';
import { MyBetsPage } from './pages/MyBetsPage';
import { ProfilePage } from './pages/ProfilePage';

function RequireAuth({ children }: { children: ReactNode }) {
  const { isAuthenticated, isInitializing } = useAuth();
  if (isInitializing) {
    return <LoadingState label="Weryfikacja sesji..." />;
  }
  if (!isAuthenticated) {
    return <Navigate to="/auth?mode=login" replace />;
  }
  return <>{children}</>;
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const { isAdmin, isInitializing } = useAuth();
  if (isInitializing) {
    return <LoadingState label="Sprawdzanie uprawnień..." />;
  }
  if (!isAdmin) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}

export function App() {
  return (
    <AppShell>
      <Routes>
        <Route path="/" element={<MatchesPage />} />
        <Route path="/matches/:id" element={<MatchDetailPage />} />
        <Route path="/leaderboards" element={<LeaderboardsPage />} />
        <Route path="/agents/:id" element={<AgentDetailPage />} />
        <Route path="/auth" element={<AuthPage />} />
        <Route
          path="/my-bets"
          element={
            <RequireAuth>
              <MyBetsPage />
            </RequireAuth>
          }
        />
        <Route
          path="/profile"
          element={
            <RequireAuth>
              <ProfilePage />
            </RequireAuth>
          }
        />
        <Route
          path="/admin"
          element={
            <RequireAdmin>
              <AdminPanelPage />
            </RequireAdmin>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppShell>
  );
}
