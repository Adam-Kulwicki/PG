import { useMemo, useState, type ReactNode } from 'react';
import { Link, NavLink, useNavigate } from 'react-router-dom';
import {
  Activity,
  ChevronDown,
  LogOut,
  Menu,
  Receipt,
  Shield,
  Trophy,
  User,
  Wallet,
  X,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { useHealth } from '../../hooks/useBackendQueries';
import { formatCurrency } from '../../utils/decimal';
import { Button } from '../ui/Primitives';

interface NavItem {
  to: string;
  label: string;
  icon: typeof Trophy;
  end?: boolean;
}

export function AppShell({ children }: { children: ReactNode }) {
  const { user, isAuthenticated, isAdmin, logout } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();
  const { data: health, isError: isHealthError } = useHealth(isAdmin);

  const [isUserMenuOpen, setUserMenuOpen] = useState(false);
  const [isMobileNavOpen, setMobileNavOpen] = useState(false);

  const navItems = useMemo<NavItem[]>(() => {
    const items: NavItem[] = [
      { to: '/', label: 'Zakłady Sportowe', icon: Activity, end: true },
    ];
    if (isAuthenticated) {
      items.push({ to: '/my-bets', label: 'Moje kupony', icon: Receipt });
    }
    items.push({ to: '/leaderboards', label: 'Rankingi', icon: Trophy });
    if (isAdmin) {
      items.push({ to: '/admin', label: 'Panel Admina', icon: Shield });
    }
    return items;
  }, [isAuthenticated, isAdmin]);

  const handleLogout = async () => {
    setUserMenuOpen(false);
    await logout();
    showToast('info', 'Wylogowano', 'Bieżący token JWT został dezaktywowany.');
    navigate('/');
  };

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-accent">
      <header className="glass-header sticky top-0 z-40 border-b border-muted/25">
        <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-4 px-4 sm:px-6">
          {/* Logo i nawigacja */}
          <div className="flex items-center gap-6">
            <Link to="/" className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-accent font-display text-sm font-bold tracking-tight text-canvas shadow-md">
                B.
              </div>
              <div className="hidden sm:block">
                <span className="block font-display text-base font-bold tracking-wider text-accent">
                  B.A.N.K.R.U.T.
                </span>
                <span className="block text-[10px] tracking-[0.18em] text-muted uppercase">
                  Zakłady Sportowe
                </span>
              </div>
            </Link>

            <nav
              className="hidden items-center gap-1 md:flex"
              aria-label="Nawigacja główna"
            >
              {navItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    className={({ isActive }) =>
                      `inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition ${
                        isActive
                          ? 'bg-surface text-accent panel-border'
                          : 'text-text-secondary hover:bg-surface/60 hover:text-accent'
                      }`
                    }
                  >
                    <Icon className="h-4 w-4 text-muted" />
                    {item.label}
                  </NavLink>
                );
              })}
            </nav>
          </div>

          {/* Prawa strona: diagnostyka (tylko ADMIN) + portfel / logowanie */}
          <div className="flex items-center gap-2.5 sm:gap-3">
            {isAdmin && (
              <Link
                to="/admin?tab=system"
                title="Diagnostyka backendu (/health)"
                className="hidden items-center gap-2 rounded-xl border border-muted/25 bg-canvas-deep px-3 py-1.5 text-xs transition hover:border-accent/45 lg:inline-flex"
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    isHealthError
                      ? 'bg-negative'
                      : health?.status === 'ok'
                        ? 'bg-positive'
                        : 'bg-warning'
                  }`}
                />
                <span className="text-text-secondary">
                  {isHealthError ? 'API offline' : 'API OK'}
                </span>
                {health && (
                  <span className="font-numeric border-l border-muted/30 pl-2 text-accent">
                    WS: {health.connectedWsAgents}
                  </span>
                )}
              </Link>
            )}

            {isAuthenticated && user ? (
              <div className="relative flex items-center gap-2">
                <Link
                  to="/my-bets"
                  className="flex items-center gap-2 rounded-xl border border-accent/35 bg-surface px-3 py-1.5 transition hover:border-accent/65"
                >
                  <Wallet className="h-4 w-4 text-accent" />
                  <span className="font-numeric text-sm font-semibold text-accent">
                    {formatCurrency(user.currentBankroll)}
                  </span>
                </Link>

                <button
                  type="button"
                  onClick={() => setUserMenuOpen((prev) => !prev)}
                  className="flex items-center gap-2 rounded-xl border border-muted/30 bg-canvas-deep px-3 py-1.5 text-sm font-medium text-accent transition hover:border-accent/45"
                >
                  <User className="h-4 w-4 text-muted" />
                  <span className="hidden max-w-[110px] truncate sm:inline">
                    {user.username}
                  </span>
                  {isAdmin && (
                    <span className="rounded bg-accent px-1.5 py-0.5 text-[10px] font-bold text-canvas">
                      ADMIN
                    </span>
                  )}
                  <ChevronDown className="h-3.5 w-3.5 text-muted" />
                </button>

                {isUserMenuOpen && (
                  <>
                    <div
                      className="fixed inset-0 z-40"
                      onClick={() => setUserMenuOpen(false)}
                    />
                    <div className="panel-border-strong absolute top-full right-0 z-50 mt-2 w-56 rounded-2xl bg-surface p-2 shadow-2xl">
                      <div className="border-b border-muted/25 px-3 py-2">
                        <p className="truncate text-sm font-semibold text-accent">
                          {user.username}
                        </p>
                        <p className="truncate text-xs text-text-secondary">
                          {user.email}
                        </p>
                      </div>
                      <Link
                        to="/profile"
                        onClick={() => setUserMenuOpen(false)}
                        className="mt-1 flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-text-secondary transition hover:bg-canvas-deep hover:text-accent"
                      >
                        <User className="h-4 w-4 text-muted" />
                        Profil i zmiana hasła
                      </Link>
                      <Link
                        to="/my-bets"
                        onClick={() => setUserMenuOpen(false)}
                        className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-text-secondary transition hover:bg-canvas-deep hover:text-accent"
                      >
                        <Receipt className="h-4 w-4 text-muted" />
                        Moje kupony
                      </Link>
                      {isAdmin && (
                        <Link
                          to="/admin"
                          onClick={() => setUserMenuOpen(false)}
                          className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-text-secondary transition hover:bg-canvas-deep hover:text-accent"
                        >
                          <Shield className="h-4 w-4 text-accent" />
                          Panel Admina
                        </Link>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleLogout()}
                        className="mt-1 flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-left text-sm text-negative transition hover:bg-negative/10"
                      >
                        <LogOut className="h-4 w-4" />
                        Wyloguj się
                      </button>
                    </div>
                  </>
                )}
              </div>
            ) : (
              <div className="flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => navigate('/auth?mode=login')}
                >
                  Zaloguj
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => navigate('/auth?mode=register')}
                >
                  Rejestracja
                </Button>
              </div>
            )}

            {/* Przycisk menu mobilnego */}
            <button
              type="button"
              onClick={() => setMobileNavOpen((prev) => !prev)}
              className="rounded-xl border border-muted/30 bg-surface p-2 text-accent md:hidden"
              aria-label="Otwórz nawigację"
            >
              {isMobileNavOpen ? (
                <X className="h-5 w-5" />
              ) : (
                <Menu className="h-5 w-5" />
              )}
            </button>
          </div>
        </div>

        {/* Nawigacja mobilna */}
        {isMobileNavOpen && (
          <nav className="border-t border-muted/20 bg-surface px-4 py-3 md:hidden">
            <div className="grid grid-cols-2 gap-2">
              {navItems.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    onClick={() => setMobileNavOpen(false)}
                    className={({ isActive }) =>
                      `flex items-center gap-2 rounded-xl px-3 py-2.5 text-sm font-medium ${
                        isActive
                          ? 'bg-accent text-canvas'
                          : 'bg-canvas-deep text-text-secondary'
                      }`
                    }
                  >
                    <Icon className="h-4 w-4" />
                    {item.label}
                  </NavLink>
                );
              })}
            </div>
          </nav>
        )}
      </header>

      <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6">
        {children}
      </main>

      <footer className="mt-10 border-t border-muted/20 bg-canvas-deep/70 py-5 text-xs text-text-secondary">
        <div className="mx-auto flex max-w-[1440px] flex-col items-center justify-between gap-2 px-4 sm:flex-row sm:px-6">
          <p>
            <strong className="font-display text-accent">B.A.N.K.R.U.T.</strong> —
            Zakłady sportowe na wirtualną walutę.
          </p>
          {isAdmin && (
            <div className="flex items-center gap-4">
              <a
                href="/docs"
                target="_blank"
                rel="noreferrer"
                className="text-muted transition hover:text-accent"
              >
                Swagger UI (/docs)
              </a>
              <a
                href="/api-docs/openapi.json"
                target="_blank"
                rel="noreferrer"
                className="text-muted transition hover:text-accent"
              >
                OpenAPI JSON
              </a>
            </div>
          )}
        </div>
      </footer>
    </div>
  );
}
