import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  KeyRound,
  LogOut,
  RefreshCw,
  ShieldCheck,
  User,
} from 'lucide-react';
import { ApiClientError } from '../api/client';
import { Button, Card, EmptyState, Input } from '../components/ui/Primitives';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { validatePassword } from '../domain/validators';
import { formatDateTime } from '../utils/date';
import {
  formatCurrency,
  formatRoi,
  formatSignedCurrency,
} from '../utils/decimal';

export function ProfilePage() {
  const {
    user,
    isAuthenticated,
    logout,
    changePassword,
    refreshProfile,
  } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [isUpdatingPassword, setUpdatingPassword] = useState(false);
  const [isRefreshing, setRefreshing] = useState(false);

  if (!isAuthenticated || !user) {
    return (
      <EmptyState
        title="Wymagane logowanie"
        description="Zaloguj się, aby zobaczyć swój profil, saldo i ustawienia bezpieczeństwa."
        action={
          <Link to="/auth?mode=login">
            <Button variant="primary">Przejdź do logowania</Button>
          </Link>
        }
      />
    );
  }

  const netProfit = user.currentBankroll - user.initialBankroll;
  const roiPct =
    user.initialBankroll > 0 ? (netProfit / user.initialBankroll) * 100 : 0;

  const handleRefresh = async () => {
    setRefreshing(true);
    await refreshProfile();
    setRefreshing(false);
    showToast('info', 'Odświeżono profil', 'Pobrano aktualne saldo z /api/v1/auth/me.');
  };

  const handleChangePassword = async (e: FormEvent) => {
    e.preventDefault();
    setPasswordError(null);

    if (!currentPassword) {
      setPasswordError('Podaj obecne hasło.');
      return;
    }
    const newPassErr = validatePassword(newPassword);
    if (newPassErr) {
      setPasswordError(newPassErr);
      return;
    }
    if (newPassword === currentPassword) {
      setPasswordError('Nowe hasło musi różnić się od obecnego.');
      return;
    }
    if (newPassword !== confirmNewPassword) {
      setPasswordError('Nowe hasła nie są identyczne.');
      return;
    }

    setUpdatingPassword(true);
    try {
      await changePassword({ currentPassword, newPassword });
      showToast(
        'success',
        'Hasło zostało zmienione',
        'Wszystkie dotychczasowe sesje zostały unieważnione. Zaloguj się nowym hasłem.'
      );
      navigate('/auth?mode=login');
    } catch (error) {
      setPasswordError(
        error instanceof ApiClientError
          ? error.message
          : 'Nie udało się zmienić hasła.'
      );
    } finally {
      setUpdatingPassword(false);
    }
  };

  const handleLogout = async () => {
    await logout();
    showToast('info', 'Wylogowano', 'Token JWT został unieważniony.');
    navigate('/');
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-accent">
            Profil i bezpieczeństwo konta
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Zarządzanie kontem typera (Argon2id + JWT HS256).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            isLoading={isRefreshing}
            onClick={() => void handleRefresh()}
          >
            <RefreshCw className="h-4 w-4" />
            Odśwież saldo
          </Button>
          <Button variant="danger" size="sm" onClick={() => void handleLogout()}>
            <LogOut className="h-4 w-4" />
            Wyloguj
          </Button>
        </div>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        {/* Informacje o koncie */}
        <Card className="p-6">
          <div className="mb-4 flex items-center gap-3 border-b border-muted/20 pb-4">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-accent text-canvas">
              <User className="h-5 w-5" />
            </div>
            <div>
              <h2 className="font-display text-lg font-bold text-accent">
                {user.username}
              </h2>
              <p className="text-xs text-text-secondary">{user.email}</p>
            </div>
          </div>

          <dl className="space-y-3 text-sm">
            <div className="flex justify-between">
              <dt className="text-text-secondary">ID konta</dt>
              <dd className="font-numeric font-semibold text-accent">#{user.id}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-text-secondary">Rola</dt>
              <dd>
                <span className="inline-flex items-center gap-1 rounded-md border border-accent/35 bg-accent/10 px-2 py-0.5 text-xs font-semibold text-accent">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  {user.role}
                </span>
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-text-secondary">Kapitał startowy</dt>
              <dd className="font-numeric text-accent">
                {formatCurrency(user.initialBankroll)}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-text-secondary">Aktualne saldo</dt>
              <dd className="font-numeric font-bold text-accent">
                {formatCurrency(user.currentBankroll)}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-text-secondary">Bilans netto / ROI</dt>
              <dd
                className={`font-numeric font-semibold ${
                  netProfit > 0
                    ? 'text-positive'
                    : netProfit < 0
                      ? 'text-negative'
                      : 'text-text-secondary'
                }`}
              >
                {formatSignedCurrency(netProfit)} ({formatRoi(roiPct)})
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-text-secondary">Data rejestracji</dt>
              <dd className="font-numeric text-xs text-text-secondary">
                {formatDateTime(user.createdAt)}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-text-secondary">Ostatnie logowanie</dt>
              <dd className="font-numeric text-xs text-text-secondary">
                {formatDateTime(user.lastLoginAt)}
              </dd>
            </div>
          </dl>
        </Card>

        {/* Zmiana hasła */}
        <Card className="p-6">
          <div className="mb-4 flex items-center gap-2 border-b border-muted/20 pb-3">
            <KeyRound className="h-5 w-5 text-accent" />
            <h2 className="font-display text-base font-semibold text-accent">
              Zmiana hasła
            </h2>
          </div>
          <p className="mb-4 text-xs leading-relaxed text-text-secondary">
            Zmiana hasła natychmiast zwiększa <span className="font-numeric text-accent">token_version</span>{' '}
            i wylogowuje wszystkie aktywne sesje na wszystkich urządzeniach.
          </p>

          {passwordError && (
            <div className="mb-4 flex items-start gap-2 rounded-xl border border-negative/45 bg-negative/10 p-3 text-xs text-negative">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{passwordError}</span>
            </div>
          )}

          <form
            onSubmit={(e) => void handleChangePassword(e)}
            className="space-y-3.5"
          >
            <div>
              <label className="mb-1 block text-xs text-text-secondary">
                Obecne hasło
              </label>
              <Input
                type="password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                autoComplete="current-password"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-secondary">
                Nowe hasło (min. 8 znaków)
              </label>
              <Input
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                autoComplete="new-password"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-secondary">
                Potwierdź nowe hasło
              </label>
              <Input
                type="password"
                value={confirmNewPassword}
                onChange={(e) => setConfirmNewPassword(e.target.value)}
                autoComplete="new-password"
              />
            </div>
            <Button
              type="submit"
              variant="primary"
              className="w-full"
              isLoading={isUpdatingPassword}
            >
              Zmień hasło i wyloguj sesje
            </Button>
          </form>
        </Card>
      </div>
    </div>
  );
}
