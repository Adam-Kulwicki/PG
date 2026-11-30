import { useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { AlertCircle } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { Button, Card, Input } from '../components/ui/Primitives';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import {
  validateEmail,
  validatePassword,
  validateUsername,
} from '../domain/validators';

export function AuthPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const mode = searchParams.get('mode') === 'register' ? 'register' : 'login';

  const { login, register } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();

  // Stan logowania
  const [identifier, setIdentifier] = useState('');
  const [loginPassword, setLoginPassword] = useState('');

  // Stan rejestracji
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [regPassword, setRegPassword] = useState('');
  const [regPasswordConfirm, setRegPasswordConfirm] = useState('');

  const [formError, setFormError] = useState<string | null>(null);
  const [isSubmitting, setSubmitting] = useState(false);

  const switchMode = (nextMode: 'login' | 'register') => {
    setFormError(null);
    setSearchParams({ mode: nextMode });
  };

  const handleLoginSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!identifier.trim() || !loginPassword) {
      setFormError('Podaj nazwę użytkownika lub adres email oraz hasło.');
      return;
    }

    setSubmitting(true);
    try {
      const profile = await login({
        identifier: identifier.trim(),
        password: loginPassword,
      });
      showToast('success', `Witaj ponownie, ${profile.username}!`);
      navigate('/');
    } catch (error) {
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : 'Nie udało się zalogować. Sprawdź połączenie z backendem.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleRegisterSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);

    const usernameErr = validateUsername(username);
    if (usernameErr) {
      setFormError(usernameErr);
      return;
    }
    const emailErr = validateEmail(email);
    if (emailErr) {
      setFormError(emailErr);
      return;
    }
    const passwordErr = validatePassword(regPassword);
    if (passwordErr) {
      setFormError(passwordErr);
      return;
    }
    if (regPassword !== regPasswordConfirm) {
      setFormError('Podane hasła nie są identyczne.');
      return;
    }

    setSubmitting(true);
    try {
      const profile = await register({
        username: username.trim(),
        email: email.trim(),
        password: regPassword,
      });
      showToast(
        'success',
        'Konto utworzone!',
        `Witaj ${profile.username}! Twój portfel startowy został zasilony.`
      );
      navigate('/');
    } catch (error) {
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : 'Rejestracja nie powiodła się.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-md py-8">
      <Card className="overflow-hidden border-brand-gold/30 p-0">
        <div className="brand-top-ribbon h-[3px] w-full" />
        <div className="p-6 sm:p-8">
        <div className="mb-6 text-center">
          <div className="mx-auto mb-3 flex h-28 w-28 items-center justify-center rounded-3xl border border-brand-gold/25 bg-canvas-deep/70 p-2">
            <img
              src="/bankrut-logo.png"
              alt="Logo BANKRUT"
              className="logo-glow h-full w-full object-contain"
            />
          </div>
          <h1 className="font-display text-2xl font-bold text-accent">
            {mode === 'login' ? 'Logowanie do konta' : 'Załóż konto typera'}
          </h1>
          <p className="mt-1 text-xs text-text-secondary">
            {mode === 'login'
              ? 'Zaloguj się nazwą użytkownika lub adresem email.'
              : 'Otrzymasz wirtualny bankroll startowy i dostęp do rankingu typerów.'}
          </p>
        </div>

        {/* Przełącznik trybu */}
        <div className="mb-6 grid grid-cols-2 rounded-xl border border-brand-grape/60 bg-canvas-deep p-1">
          <button
            type="button"
            onClick={() => switchMode('login')}
            className={`cursor-pointer rounded-lg py-2 text-xs font-semibold transition ${
              mode === 'login'
                ? 'brand-cta font-bold'
                : 'text-text-secondary hover:text-accent'
            }`}
          >
            Logowanie
          </button>
          <button
            type="button"
            onClick={() => switchMode('register')}
            className={`cursor-pointer rounded-lg py-2 text-xs font-semibold transition ${
              mode === 'register'
                ? 'brand-cta font-bold'
                : 'text-text-secondary hover:text-accent'
            }`}
          >
            Rejestracja
          </button>
        </div>

        {formError && (
          <div className="mb-4 flex items-start gap-2 rounded-xl border border-negative/45 bg-negative/10 p-3 text-xs text-negative">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{formError}</span>
          </div>
        )}

        {mode === 'login' ? (
          <form onSubmit={(e) => void handleLoginSubmit(e)} className="space-y-4">
            <div>
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Nazwa użytkownika lub email
              </label>
              <Input
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="jan_typer lub jan@example.com"
                autoComplete="username"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Hasło
              </label>
              <Input
                type="password"
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                placeholder="••••••••"
                autoComplete="current-password"
              />
            </div>
            <Button
              type="submit"
              variant="primary"
              size="lg"
              className="w-full"
              isLoading={isSubmitting}
            >
              Zaloguj się
            </Button>
          </form>
        ) : (
          <form onSubmit={(e) => void handleRegisterSubmit(e)} className="space-y-4">
            <div>
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Nazwa użytkownika (3–40 znaków: A-Z, 0-9, _ lub -)
              </label>
              <Input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="jan_typer"
                autoComplete="username"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Adres email
              </label>
              <Input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="jan@example.com"
                autoComplete="email"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Hasło (minimum 8 znaków)
              </label>
              <Input
                type="password"
                value={regPassword}
                onChange={(e) => setRegPassword(e.target.value)}
                placeholder="Minimum 8 znaków"
                autoComplete="new-password"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-text-secondary">
                Powtórz hasło
              </label>
              <Input
                type="password"
                value={regPasswordConfirm}
                onChange={(e) => setRegPasswordConfirm(e.target.value)}
                placeholder="Powtórz hasło"
                autoComplete="new-password"
              />
            </div>
            <Button
              type="submit"
              variant="primary"
              size="lg"
              className="w-full"
              isLoading={isSubmitting}
            >
              Utwórz konto
            </Button>
          </form>
        )}
        </div>
      </Card>
    </div>
  );
}
