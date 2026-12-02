import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  CheckCircle2,
  ClipboardList,
  Receipt,
  Trash2,
  Wallet,
} from 'lucide-react';
import { ApiClientError } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { useBetSlip } from '../../context/BetSlipContext';
import { useToast } from '../../context/ToastContext';
import {
  calculatePotentialReturn,
  formatSelectionLabel,
  formatSelectionShort,
} from '../../domain/odds';
import {
  MAX_BET_NOTE_LEN,
  validateBetNote,
  validateStakeInput,
} from '../../domain/validators';
import { useMyBets, usePlaceUserBet } from '../../hooks/useBackendQueries';
import { formatDateTime } from '../../utils/date';
import {
  formatCurrency,
  formatOdds,
  formatSignedCurrency,
  roundToCents,
} from '../../utils/decimal';
import { MatchLabelLink } from '../ui/MatchLabelLink';
import {
  BetStatusBadge,
  Button,
  Card,
  Input,
  SportBadge,
} from '../ui/Primitives';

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
  const { data: recentBets } = useMyBets({ limit: 8 }, isAuthenticated);

  const [panelTab, setPanelTab] = useState<'slip' | 'myBets'>('slip');
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [lastPlacedSummary, setLastPlacedSummary] = useState<{
    matchLabel: string;
    selectionLabel: string;
    stake: number;
    odds: number;
    newBankroll: number;
  } | null>(null);

  // Kliknięcie kursu na tablicy natychmiast przełącza panel na zakładkę „Kupon”.
  useEffect(() => {
    if (draft) {
      setPanelTab('slip');
    }
  }, [draft]);

  const pendingCount = (recentBets ?? []).filter(
    (b) => b.status === 'PENDING'
  ).length;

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
    <Card className="overflow-hidden p-0">
      <div className="brand-top-ribbon h-[3px] w-full" />

      {/* Zakładki panelu bukmacherskiego: Kupon | Moje zakłady */}
      <div
        className={`grid border-b border-brand-grape/60 bg-canvas-deep/85 ${
          isAuthenticated ? 'grid-cols-2' : 'grid-cols-1'
        }`}
      >
        <button
          type="button"
          onClick={() => setPanelTab('slip')}
          className={`flex cursor-pointer items-center justify-center gap-2 border-b-2 px-3 py-3 text-xs font-bold tracking-wide uppercase transition ${
            panelTab === 'slip'
              ? 'border-brand-gold bg-surface text-brand-gold'
              : 'border-transparent text-text-secondary hover:text-accent'
          }`}
        >
          <Receipt className="h-4 w-4" />
          Kupon
          {draft && (
            <span className="brand-cta font-numeric flex h-5 min-w-[20px] items-center justify-center rounded-full px-1.5 text-[10px] font-bold">
              1
            </span>
          )}
        </button>

        {isAuthenticated && (
          <button
            type="button"
            onClick={() => setPanelTab('myBets')}
            className={`flex cursor-pointer items-center justify-center gap-2 border-b-2 px-3 py-3 text-xs font-bold tracking-wide uppercase transition ${
              panelTab === 'myBets'
                ? 'border-brand-gold bg-surface text-brand-gold'
                : 'border-transparent text-text-secondary hover:text-accent'
            }`}
          >
            <ClipboardList className="h-4 w-4" />
            Moje zakłady
            {pendingCount > 0 && (
              <span className="font-numeric rounded-full border border-brand-gold/45 bg-brand-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-brand-gold">
                {pendingCount}
              </span>
            )}
          </button>
        )}
      </div>

      <div className="p-4">
        {panelTab === 'myBets' && isAuthenticated ? (
          <div className="space-y-3">
            {!recentBets || recentBets.length === 0 ? (
              <div className="rounded-xl border border-dashed border-brand-grape/70 bg-canvas-deep/60 px-4 py-8 text-center">
                <p className="text-sm font-medium text-accent">
                  Brak postawionych kuponów
                </p>
                <p className="mt-1 text-xs text-text-secondary">
                  Wybierz kurs na tablicy meczów, aby postawić pierwszy zakład.
                </p>
              </div>
            ) : (
              <div className="max-h-[460px] space-y-2.5 overflow-y-auto pr-0.5">
                {recentBets.map((bet) => (
                  <div
                    key={bet.id}
                    className="rounded-xl border border-brand-grape/55 bg-canvas-deep/80 p-3 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <MatchLabelLink matchId={bet.matchId} />
                      <BetStatusBadge status={bet.status} />
                    </div>
                    <div className="mt-2 flex items-center justify-between border-t border-brand-grape/35 pt-2">
                      <span className="font-numeric font-semibold text-brand-gold">
                        Typ {formatSelectionShort(bet.betSelection)} @{' '}
                        {formatOdds(bet.oddsTaken)}
                      </span>
                      <span className="font-numeric text-text-secondary">
                        Stawka: {formatCurrency(bet.stake, false)}
                      </span>
                    </div>
                    {bet.status !== 'PENDING' && (
                      <div className="font-numeric mt-1 text-right text-[11px] font-semibold">
                        <span
                          className={
                            bet.profitLoss > 0
                              ? 'text-positive'
                              : bet.profitLoss < 0
                                ? 'text-negative'
                                : 'text-text-secondary'
                          }
                        >
                          Bilans: {formatSignedCurrency(bet.profitLoss)}
                        </span>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            <Link
              to="/my-bets"
              className="block rounded-xl border border-brand-grape/70 bg-canvas-deep py-2 text-center text-xs font-semibold text-brand-gold transition hover:border-brand-gold"
            >
              Pełna historia kuponów →
            </Link>
          </div>
        ) : !draft ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-dashed border-brand-grape/70 bg-canvas-deep/60 px-4 py-8 text-center">
              <p className="text-sm font-semibold text-accent">
                Twój kupon jest pusty
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-text-secondary">
                Kliknij dowolny kurs (<span className="font-numeric font-bold text-brand-gold">1</span>,{' '}
                <span className="font-numeric font-bold text-brand-gold">X</span> lub{' '}
                <span className="font-numeric font-bold text-brand-gold">2</span>) w tabeli meczów,
                aby dodać typ do kuponu.
              </p>
            </div>

            {lastPlacedSummary && (
              <div className="rounded-xl border border-positive/40 bg-positive/10 p-3.5 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-positive">
                  <CheckCircle2 className="h-4 w-4" />
                  Ostatnio postawiony kupon
                </div>
                <p className="mt-1.5 font-medium text-accent">
                  {lastPlacedSummary.matchLabel}
                </p>
                <p className="mt-0.5 text-text-secondary">
                  {lastPlacedSummary.selectionLabel} · kurs{' '}
                  <span className="font-numeric font-semibold text-brand-gold">
                    {formatOdds(lastPlacedSummary.odds)}
                  </span>{' '}
                  · stawka{' '}
                  <span className="font-numeric text-accent">
                    {formatCurrency(lastPlacedSummary.stake)}
                  </span>
                </p>
                <Link
                  to="/my-bets"
                  className="mt-2 inline-block font-semibold text-brand-gold underline decoration-brand-orange/50 underline-offset-2 hover:decoration-brand-gold"
                >
                  Zobacz historię kuponów →
                </Link>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-4">
            {/* Wybrane zdarzenie */}
            <div className="rounded-xl border border-brand-gold/40 bg-canvas-deep p-3.5">
              <div className="flex items-center justify-between gap-2">
                <SportBadge sport={draft.match.sport} />
                <button
                  type="button"
                  onClick={() => {
                    setSubmitError(null);
                    clearSlip();
                  }}
                  className="inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] text-muted transition hover:bg-surface hover:text-negative"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Usuń
                </button>
              </div>
              <Link
                to={`/matches/${draft.match.id}`}
                className="mt-2 block text-sm font-semibold text-accent hover:text-brand-gold hover:underline"
              >
                {draft.match.homeName} <span className="text-muted">vs</span>{' '}
                {draft.match.awayName}
              </Link>
              <p className="font-numeric mt-0.5 text-[10px] text-muted">
                {draft.match.competitionName} · {formatDateTime(draft.match.matchDate)}
              </p>

              <div className="mt-2.5 flex items-center justify-between rounded-lg border border-brand-grape/65 bg-surface-elevated px-3 py-2">
                <div>
                  <span className="block text-[10px] tracking-wider text-text-secondary uppercase">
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
                  <span className="block text-[10px] tracking-wider text-text-secondary uppercase">
                    Kurs
                  </span>
                  <span className="font-numeric text-lg font-bold text-brand-gold">
                    {formatOdds(draft.odds)}
                  </span>
                </div>
              </div>
            </div>

            <div className="ticket-divider" />

            {/* Stawka */}
            <div>
              <div className="mb-1.5 flex items-center justify-between text-xs">
                <label
                  htmlFor="bet-slip-stake"
                  className="font-medium text-text-secondary"
                >
                  Stawka (PLN)
                </label>
                {isAuthenticated && user && (
                  <span className="font-numeric inline-flex items-center gap-1 text-text-secondary">
                    <Wallet className="h-3.5 w-3.5 text-brand-gold" />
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
                    className="font-numeric cursor-pointer rounded-lg border border-brand-grape/70 bg-canvas-deep px-2.5 py-1 text-xs text-text-secondary transition hover:border-brand-gold hover:text-brand-gold"
                  >
                    {amount}
                  </button>
                ))}
                {isAuthenticated && user && (
                  <>
                    <button
                      type="button"
                      onClick={() => handleApplyBankrollFraction(0.05)}
                      className="font-numeric cursor-pointer rounded-lg border border-brand-grape/70 bg-canvas-deep px-2.5 py-1 text-xs text-brand-gold transition hover:border-brand-gold"
                    >
                      5%
                    </button>
                    <button
                      type="button"
                      onClick={() => handleApplyBankrollFraction(0.1)}
                      className="font-numeric cursor-pointer rounded-lg border border-brand-grape/70 bg-canvas-deep px-2.5 py-1 text-xs text-brand-gold transition hover:border-brand-gold"
                    >
                      10%
                    </button>
                  </>
                )}
              </div>
              {!stakeValidation.isValid && stakeInput.trim().length > 0 && (
                <p className="mt-1.5 text-xs text-negative">
                  {stakeValidation.error}
                </p>
              )}
            </div>

            {/* Notatka */}
            <div>
              <div className="mb-1 flex items-center justify-between text-xs">
                <label htmlFor="bet-slip-note" className="text-text-secondary">
                  Notatka (opcjonalnie)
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
                className="w-full resize-none rounded-xl border border-muted/35 bg-canvas-deep px-3 py-2 text-xs text-accent placeholder:text-muted/75 focus:border-brand-gold/80 focus:outline-none"
              />
              {noteError && (
                <p className="mt-1 text-xs text-negative">{noteError}</p>
              )}
            </div>

            {/* Podsumowanie potencjalnej wygranej */}
            <div className="ticket-divider pt-3">
              <div className="space-y-1.5 rounded-xl border border-brand-gold/35 bg-canvas-deep/90 p-3.5 text-xs">
                <div className="flex items-center justify-between text-text-secondary">
                  <span>Kurs całkowity</span>
                  <span className="font-numeric font-bold text-accent">
                    {formatOdds(draft.odds)}
                  </span>
                </div>
                <div className="flex items-center justify-between text-text-secondary">
                  <span>Ewentualna wygrana</span>
                  <span className="font-numeric text-base font-bold text-brand-gold">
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
            </div>

            {submitError && (
              <div className="flex items-start gap-2 rounded-xl border border-brand-terracotta/55 bg-brand-terracotta/15 p-3 text-xs text-negative">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{submitError}</span>
              </div>
            )}

            {isAuthenticated ? (
              <Button
                variant="primary"
                size="lg"
                className="w-full tracking-wide uppercase"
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
                  Nie masz konta?{' '}
                  <Link
                    to="/auth?mode=register"
                    className="font-medium text-brand-gold underline decoration-brand-orange/50 underline-offset-2"
                  >
                    Zarejestruj się i odbierz bankroll
                  </Link>
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
