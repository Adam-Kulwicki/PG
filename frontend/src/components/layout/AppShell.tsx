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
    <div className="flex min-h-screen flex-col text-accent">
      <header className="glass-header sticky top-0 z-40">
        {/* Stała wysokość 4.25rem w border-box (razem z paskiem 3px i dolną ramką 1px),
            dzięki czemu 4.25rem + py-5 (1.25rem) zawsze równa się dokładnie 5.5rem przy każdym zoomie/DPR. */}
        <div className="flex h-[4.25rem] flex-col border-b border-brand-grape/55">
          {/* Cienki pasek gradientowy z pełnej 5-kolorowej palety */}
          <div className="brand-top-ribbon h-[3px] w-full shrink-0" />

          <div className="mx-auto flex w-full max-w-[1560px] flex-1 items-center justify-between gap-4 px-4 sm:px-6">
          {/* Logo i nawigacja */}
          <div className="flex items-center gap-6">
            <Link to="/" className="group flex items-center gap-2.5">
              <img
                src="/bankrut-logo.png"
                alt="Logo BANKRUT"
                className="h-11 w-11 shrink-0 object-contain transition-transform duration-200 group-hover:scale-105"
              />
              <div className="hidden sm:block">
                <span className="brand-wordmark block font-display text-lg font-bold tracking-wider">
                  BANKRUT
                </span>
                <span className="block text-[10px] font-medium tracking-[0.18em] text-text-secondary uppercase">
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
                      `relative inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition ${
                        isActive
                          ? 'border border-brand-gold/40 bg-brand-grape/55 text-accent shadow-sm'
                          : 'border border-transparent text-text-secondary hover:bg-surface/80 hover:text-accent'
                      }`
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <Icon
                          className={`h-4 w-4 ${
                            isActive ? 'text-brand-gold' : 'text-muted'
                          }`}
                        />
                        {item.label}
                      </>
                    )}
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
                className="hidden items-center gap-2 rounded-xl border border-brand-grape/70 bg-canvas-deep px-3 py-1.5 text-xs transition hover:border-brand-gold/60 lg:inline-flex"
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    isHealthError
                      ? 'bg-brand-terracotta'
                      : health?.status === 'ok'
                        ? 'bg-positive'
                        : 'bg-brand-gold'
                  }`}
                />
                <span className="text-text-secondary">
                  {isHealthError ? 'API offline' : 'API OK'}
                </span>
                {health && (
                  <span className="font-numeric border-l border-brand-grape/70 pl-2 text-brand-gold">
                    WS: {health.connectedWsAgents}
                  </span>
                )}
              </Link>
            )}

            {isAuthenticated && user ? (
              <div className="relative flex items-center gap-2">
                <Link
                  to="/my-bets"
                  className="flex items-center gap-2 rounded-xl border border-brand-gold/50 bg-surface-elevated px-3 py-1.5 shadow-sm transition hover:border-brand-gold"
                >
                  <Wallet className="h-4 w-4 text-brand-gold" />
                  <span className="font-numeric text-sm font-bold text-brand-gold">
                    {formatCurrency(user.currentBankroll)}
                  </span>
                </Link>

                <button
                  type="button"
                  onClick={() => setUserMenuOpen((prev) => !prev)}
                  className="flex cursor-pointer items-center gap-2 rounded-xl border border-brand-grape/80 bg-canvas-deep px-3 py-1.5 text-sm font-medium text-accent transition hover:border-brand-orange/60"
                >
                  <User className="h-4 w-4 text-brand-orange" />
                  <span className="hidden max-w-[110px] truncate sm:inline">
                    {user.username}
                  </span>
                  {isAdmin && (
                    <span className="brand-cta rounded px-1.5 py-0.5 text-[10px] font-bold">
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
                    <div className="panel-border-strong absolute top-full right-0 z-50 mt-2 w-56 rounded-2xl bg-surface p-2 shadow-2xl shadow-canvas-deep/80">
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
                        <User className="h-4 w-4 text-brand-orange" />
                        Profil i zmiana hasła
                      </Link>
                      <Link
                        to="/my-bets"
                        onClick={() => setUserMenuOpen(false)}
                        className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-text-secondary transition hover:bg-canvas-deep hover:text-accent"
                      >
                        <Receipt className="h-4 w-4 text-brand-gold" />
                        Moje kupony
                      </Link>
                      {isAdmin && (
                        <Link
                          to="/admin"
                          onClick={() => setUserMenuOpen(false)}
                          className="flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm text-text-secondary transition hover:bg-canvas-deep hover:text-accent"
                        >
                          <Shield className="h-4 w-4 text-brand-gold" />
                          Panel Admina
                        </Link>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleLogout()}
                        className="mt-1 flex w-full cursor-pointer items-center gap-2.5 rounded-xl px-3 py-2 text-left text-sm text-negative transition hover:bg-brand-terracotta/15"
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
              className="rounded-xl border border-brand-grape bg-surface p-2 text-accent md:hidden"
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
        </div>

        {/* Nawigacja mobilna */}
        {isMobileNavOpen && (
          <nav className="border-b border-brand-grape/50 bg-surface px-4 py-3 md:hidden">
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
                          ? 'brand-cta font-bold'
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

      <main className="mx-auto w-full max-w-[1560px] flex-1 px-4 py-5 sm:px-6">
        {children}
      </main>

      <footer className="mt-10 border-t border-brand-grape/45 bg-canvas-deep/85 py-5 text-xs text-text-secondary">
        <div className="mx-auto flex max-w-[1560px] flex-col items-center justify-between gap-3 px-4 sm:flex-row sm:px-6">
          <div className="flex items-center gap-2.5">
            <img
              src="/bankrut-logo.png"
              alt="BANKRUT"
              className="h-7 w-7 object-contain"
            />
            <p>
              <strong className="brand-wordmark font-display tracking-wide">
                BANKRUT
              </strong>{' '}
              — Zakłady sportowe na wirtualną walutę.
            </p>
          </div>
          {isAdmin && (
            <div className="flex items-center gap-4">
              <a
                href="/docs"
                target="_blank"
                rel="noreferrer"
                className="text-brand-gold/85 transition hover:text-brand-gold"
              >
                Swagger UI (/docs)
              </a>
              <a
                href="/api-docs/openapi.json"
                target="_blank"
                rel="noreferrer"
                className="text-brand-gold/85 transition hover:text-brand-gold"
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
