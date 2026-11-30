import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, CheckCircle2, Receipt, Trash2, Wallet } from 'lucide-react';
import { ApiClientError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useBetSlip } from '../../context/BetSlipContext';
import { useToast } from '../../context/ToastContext';
import {
  calculatePotentialReturn,
  formatSelectionLabel,
} from '../../domain/odds';
import {
  MAX_BET_NOTE_LEN,
  validateBetNote,
  validateStakeInput,
} from '../../domain/validators';
import { usePlaceUserBet } from '../../hooks/useBackendQueries';
import { formatDateTime } from '../../utils/date';
import { formatCurrency, formatOdds, roundToCents } from '../../utils/decimal';
import { Button, Card, Input, SportBadge } from '../ui/Primitives';

const QUICK_STAKE_AMOUNTS = [10, 25, 50, 100];

export function BetSlipPanel() {
  const { user, isAuthenticated } = useAuth();
  const {
    draft,
    stakeInput,
    noteInput,
    clearSlip,
    setStakeInput,
    setNoteInput,
  } = useBetSlip();
  const { showToast } = useToast();
  const navigate = useNavigate();
  const placeBetMutation = usePlaceUserBet();

  const [submitError, setSubmitError] = useState<string | null>(null);
  const [lastPlacedSummary, setLastPlacedSummary] = useState<{
    matchLabel: string;
    selectionLabel: string;
    stake: number;
    odds: number;
    newBankroll: number;
  } | null>(null);

  const stakeValidation = validateStakeInput(
    stakeInput,
    isAuthenticated && user ? user.currentBankroll : undefined
  );
  const noteError = validateBetNote(noteInput);

  const potentialReturn =
    draft && stakeValidation.isValid
      ? calculatePotentialReturn(stakeValidation.parsedValue, draft.odds)
      : { totalPayout: 0, netProfit: 0 };

  const handleApplyBankrollFraction = (fraction: number) => {
    if (!user) {
      return;
    }
    const computed = Math.max(1, roundToCents(user.currentBankroll * fraction));
    setStakeInput(computed.toFixed(2));
    setSubmitError(null);
  };

  const handlePlaceBet = async () => {
    setSubmitError(null);
    if (!draft) {
      return;
    }
    if (!isAuthenticated) {
      navigate('/auth?mode=login');
      return;
    }
    if (!stakeValidation.isValid) {
      setSubmitError(stakeValidation.error);
      return;
    }
    if (noteError) {
      setSubmitError(noteError);
      return;
    }

    try {
      const result = await placeBetMutation.mutateAsync({
        matchId: draft.match.id,
        selection: draft.selection,
        stake: stakeValidation.parsedValue,
        note: noteInput,
      });

      const matchLabel = `${draft.match.homeName} vs ${draft.match.awayName}`;
      const selectionLabel = formatSelectionLabel(
        draft.selection,
        draft.match.homeName,
        draft.match.awayName
      );

      setLastPlacedSummary({
        matchLabel,
        selectionLabel,
        stake: result.bet.stake,
        odds: result.bet.oddsTaken,
        newBankroll: result.newBankroll,
      });

      showToast(
        'success',
        'Kupon przyjęty!',
        `${selectionLabel} po kursie ${formatOdds(result.bet.oddsTaken)}. Nowe saldo: ${formatCurrency(result.newBankroll)}`
      );
      clearSlip();
    } catch (error) {
      const message =
        error instanceof ApiClientError
          ? error.message
          : 'Nie udało się wysłać kuponu. Spróbuj ponownie.';
      setSubmitError(message);
      showToast('error', 'Zakład odrzucony', message);
    }
  };

  return (
    <Card className="p-5">
      <div className="mb-4 flex items-center justify-between border-b border-muted/25 pb-3">
        <div className="flex items-center gap-2">
          <Receipt className="h-5 w-5 text-accent" />
          <h2 className="font-display text-base font-semibold text-accent">
            Kupon bukmacherski
          </h2>
        </div>
        {draft && (
          <button
            type="button"
            onClick={() => {
              setSubmitError(null);
              clearSlip();
            }}
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-muted transition hover:bg-canvas-deep hover:text-negative"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Wyczyść
          </button>
        )}
      </div>

      {!draft ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-dashed border-muted/35 bg-canvas-deep/60 px-4 py-8 text-center">
            <p className="text-sm font-medium text-accent">
              Twój kupon jest pusty
            </p>
            <p className="mt-1 text-xs leading-relaxed text-text-secondary">
              Kliknij wybrany kurs (<span className="font-numeric text-accent">1</span>,{' '}
              <span className="font-numeric text-accent">X</span> lub{' '}
              <span className="font-numeric text-accent">2</span>) przy nadchodzącym meczu,
              aby przygotować zakład.
            </p>
          </div>

          {lastPlacedSummary && (
            <div className="rounded-xl border border-positive/35 bg-positive/10 p-3.5 text-xs">
              <div className="flex items-center gap-1.5 font-semibold text-positive">
                <CheckCircle2 className="h-4 w-4" />
                Ostatnio postawiony kupon
              </div>
              <p className="mt-1.5 font-medium text-accent">
                {lastPlacedSummary.matchLabel}
              </p>
              <p className="mt-0.5 text-text-secondary">
                {lastPlacedSummary.selectionLabel} · kurs{' '}
                <span className="font-numeric text-accent">
                  {formatOdds(lastPlacedSummary.odds)}
                </span>{' '}
                · stawka{' '}
                <span className="font-numeric text-accent">
                  {formatCurrency(lastPlacedSummary.stake)}
                </span>
              </p>
              <Link
                to="/my-bets"
                className="mt-2 inline-block font-medium text-accent underline decoration-muted underline-offset-2 hover:decoration-accent"
              >
                Zobacz historię kuponów →
              </Link>
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {/* Podsumowanie wybranego zdarzenia */}
          <div className="rounded-xl border border-accent/35 bg-canvas-deep p-3.5">
            <div className="flex items-center justify-between gap-2">
              <SportBadge sport={draft.match.sport} />
              <span className="font-numeric text-[11px] text-text-secondary">
                {formatDateTime(draft.match.matchDate)}
              </span>
            </div>
            <Link
              to={`/matches/${draft.match.id}`}
              className="mt-2 block text-sm font-semibold text-accent hover:underline"
            >
              {draft.match.homeName} <span className="text-muted">vs</span>{' '}
              {draft.match.awayName}
            </Link>
            <div className="mt-2.5 flex items-center justify-between rounded-lg bg-surface px-3 py-2">
              <div>
                <span className="block text-[10px] tracking-wider text-muted uppercase">
                  Twój typ
                </span>
                <span className="text-sm font-semibold text-accent">
                  {formatSelectionLabel(
                    draft.selection,
                    draft.match.homeName,
                    draft.match.awayName
                  )}
                </span>
              </div>
              <div className="text-right">
                <span className="block text-[10px] tracking-wider text-muted uppercase">
                  Kurs
                </span>
                <span className="font-numeric text-lg font-bold text-accent">
                  {formatOdds(draft.odds)}
                </span>
              </div>
            </div>
          </div>

          {/* Stawka */}
          <div>
            <div className="mb-1.5 flex items-center justify-between text-xs">
              <label htmlFor="bet-slip-stake" className="font-medium text-text-secondary">
                Stawka (PLN)
              </label>
              {isAuthenticated && user && (
                <span className="font-numeric inline-flex items-center gap-1 text-text-secondary">
                  <Wallet className="h-3.5 w-3.5 text-muted" />
                  {formatCurrency(user.currentBankroll)}
                </span>
              )}
            </div>
            <Input
              id="bet-slip-stake"
              type="text"
              inputMode="decimal"
              value={stakeInput}
              onChange={(e) => {
                setStakeInput(e.target.value);
                setSubmitError(null);
              }}
              placeholder="np. 50.00"
              className="font-numeric text-base font-semibold"
            />
            <div className="mt-2 flex flex-wrap gap-1.5">
              {QUICK_STAKE_AMOUNTS.map((amount) => (
                <button
                  key={amount}
                  type="button"
                  onClick={() => {
                    setStakeInput(amount.toFixed(2));
                    setSubmitError(null);
                  }}
                  className="font-numeric rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-1 text-xs text-text-secondary transition hover:border-accent/60 hover:text-accent"
                >
                  {amount}
                </button>
              ))}
              {isAuthenticated && user && (
                <>
                  <button
                    type="button"
                    onClick={() => handleApplyBankrollFraction(0.05)}
                    className="font-numeric rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-1 text-xs text-accent transition hover:border-accent/60"
                  >
                    5%
                  </button>
                  <button
                    type="button"
                    onClick={() => handleApplyBankrollFraction(0.1)}
                    className="font-numeric rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-1 text-xs text-accent transition hover:border-accent/60"
                  >
                    10%
                  </button>
                </>
              )}
            </div>
            {!stakeValidation.isValid && stakeInput.trim().length > 0 && (
              <p className="mt-1.5 text-xs text-negative">{stakeValidation.error}</p>
            )}
          </div>

          {/* Opcjonalna notatka */}
          <div>
            <div className="mb-1 flex items-center justify-between text-xs">
              <label htmlFor="bet-slip-note" className="text-text-secondary">
                Notatka do kuponu (opcjonalnie)
              </label>
              <span
                className={`font-numeric text-[11px] ${
                  noteInput.length > MAX_BET_NOTE_LEN
                    ? 'text-negative'
                    : 'text-muted'
                }`}
              >
                {noteInput.length}/{MAX_BET_NOTE_LEN}
              </span>
            </div>
            <textarea
              id="bet-slip-note"
              rows={2}
              value={noteInput}
              onChange={(e) => {
                setNoteInput(e.target.value);
                setSubmitError(null);
              }}
              placeholder="Np. dobra seria gospodarzy u siebie..."
              className="w-full resize-none rounded-xl border border-muted/30 bg-canvas-deep px-3 py-2 text-xs text-accent placeholder:text-muted/70 focus:border-accent/70 focus:outline-none"
            />
            {noteError && (
              <p className="mt-1 text-xs text-negative">{noteError}</p>
            )}
          </div>

          {/* Podsumowanie potencjalnej wygranej */}
          <div className="space-y-1.5 rounded-xl bg-canvas-deep/80 p-3 text-xs">
            <div className="flex items-center justify-between text-text-secondary">
              <span>Potencjalna wygrana</span>
              <span className="font-numeric text-sm font-bold text-accent">
                {formatCurrency(potentialReturn.totalPayout)}
              </span>
            </div>
            <div className="flex items-center justify-between text-text-secondary">
              <span>Zysk netto</span>
              <span className="font-numeric font-semibold text-positive">
                +{formatCurrency(potentialReturn.netProfit)}
              </span>
            </div>
          </div>

          {submitError && (
            <div className="flex items-start gap-2 rounded-xl border border-negative/45 bg-negative/10 p-3 text-xs text-negative">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{submitError}</span>
            </div>
          )}

          {isAuthenticated ? (
            <Button
              variant="primary"
              size="lg"
              className="w-full"
              isLoading={placeBetMutation.isPending}
              disabled={!stakeValidation.isValid || Boolean(noteError)}
              onClick={() => void handlePlaceBet()}
            >
              Postaw kupon
            </Button>
          ) : (
            <div className="space-y-2">
              <Button
                variant="primary"
                size="lg"
                className="w-full"
                onClick={() => navigate('/auth?mode=login')}
              >
                Zaloguj się, aby postawić
              </Button>
              <p className="text-center text-[11px] text-text-secondary">
                Nie masz jeszcze konta?{' '}
                <Link
                  to="/auth?mode=register"
                  className="text-accent underline decoration-muted underline-offset-2"
                >
                  Zarejestruj się i odbierz wirtualny bankroll
                </Link>
              </p>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
