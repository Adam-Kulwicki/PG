import { useMemo } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Calendar, CheckCircle2, Trophy } from 'lucide-react';
import { BetSlipPanel } from '../components/matches/BetSlipPanel';
import { MatchDetailsSections } from '../components/matches/MatchDetailsSections';
import {
  Button,
  Card,
  EmptyState,
  LoadingState,
  MatchStatusBadge,
  SportBadge,
} from '../components/ui/Primitives';
import { useAuth } from '../context/AuthContext';
import { useBetSlip } from '../context/BetSlipContext';
import { formatSelectionShort, isMatchBettable } from '../domain/odds';
import type { BetSelection, MatchItem } from '../domain/types';
import { useMatchDetail, useMyBets } from '../hooks/useBackendQueries';
import { formatDateTime } from '../utils/date';
import { formatOdds } from '../utils/decimal';

/**
 * Zwraca czytelny dopisek pod wynikiem końcowym, gdy mecz NHL rozstrzygnął się po OT lub SO.
 */
function formatHockeyResultSubtitle(match: MatchItem): string | null {
  if (match.matchDetails.sportType !== 'hockey') {
    return null;
  }
  const normalizedOutcome = match.matchDetails.outcomeType?.toUpperCase();
  if (normalizedOutcome === 'OT') {
    return 'Po dogrywce (OT)';
  }
  if (normalizedOutcome === 'SO') {
    return 'Po rzutach karnych (SO)';
  }
  return null;
}

export function MatchDetailPage() {
  const { id } = useParams();
  const matchId = id ? Number.parseInt(id, 10) : null;
  const { isAuthenticated } = useAuth();
  const { draft, selectOutcome } = useBetSlip();

  const { data: match, isLoading, isError, error } = useMatchDetail(matchId);
  const { data: myBets } = useMyBets({ limit: 500 }, isAuthenticated);

  const existingBet = useMemo(
    () => (myBets ?? []).find((bet) => bet.matchId === matchId),
    [myBets, matchId]
  );

  if (isLoading) {
    return <LoadingState label="Wczytywanie szczegółów spotkania..." />;
  }

  if (isError || !match) {
    return (
      <EmptyState
        title="Nie znaleziono spotkania"
        description={
          error instanceof Error
            ? error.message
            : 'Mecz o podanym identyfikatorze nie istnieje.'
        }
        action={
          <Link to="/">
            <Button variant="secondary">Wróć do Zakładów Sportowych</Button>
          </Link>
        }
      />
    );
  }

  const canBet = isMatchBettable(match) && !existingBet;
  const hasDrawMarket =
    match.sport.toUpperCase() === 'FOOTBALL' || match.oddsDraw !== null;
  const hasAnyOdds = match.oddsHome !== null && match.oddsAway !== null;
  const hockeyResultSubtitle = formatHockeyResultSubtitle(match);

  const renderOddsCard = (
    selection: BetSelection,
    title: string,
    shortLabel: string,
    oddsValue: number | null
  ) => {
    const isSelected =
      draft?.match.id === match.id && draft?.selection === selection;
    const isClickable = canBet && oddsValue !== null;
    const isExisting = existingBet?.betSelection === selection;

    return (
      <button
        type="button"
        disabled={!isClickable}
        onClick={() => {
          if (oddsValue !== null && canBet) {
            selectOutcome(match, selection, oddsValue);
          }
        }}
        className={`flex flex-1 flex-col items-center justify-center rounded-2xl border p-4 transition duration-150 ${
          isSelected
            ? 'brand-cta border-brand-gold'
            : isExisting
              ? 'border-positive/60 bg-positive/15 text-positive'
              : isClickable
                ? 'cursor-pointer border-brand-grape/80 bg-canvas-deep text-brand-gold hover:-translate-y-0.5 hover:border-brand-gold/80 hover:bg-brand-grape/65'
                : 'cursor-default border-muted/20 bg-canvas-deep/50 text-muted'
        }`}
      >
        <span
          className={`text-xs font-medium ${
            isSelected ? 'text-canvas-deep/80' : 'text-text-secondary'
          }`}
        >
          {shortLabel} · {title}
        </span>
        <span className="font-numeric mt-1 text-2xl font-bold">
          {formatOdds(oddsValue)}
        </span>
      </button>
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4">
        <Link
          to="/"
          className="inline-flex items-center gap-2 text-sm text-text-secondary transition hover:text-accent"
        >
          <ArrowLeft className="h-4 w-4" />
          Powrót do Zakładów Sportowych
        </Link>
        <span className="font-numeric text-xs text-muted">ID #{match.id}</span>
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-12">
        <div className="space-y-5 lg:col-span-8">
          {/* Główna tablica wyników */}
          <Card className="p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <SportBadge sport={match.sport} />
                <span className="text-sm font-medium text-accent">
                  {match.competitionName}
                </span>
                <span className="font-numeric text-xs text-muted">
                  ({match.competitionCode} · {match.season})
                </span>
              </div>
              <div className="flex items-center gap-2.5">
                <MatchStatusBadge status={match.status} />
                <span className="font-numeric inline-flex items-center gap-1.5 text-xs text-text-secondary">
                  <Calendar className="h-3.5 w-3.5 text-muted" />
                  {formatDateTime(match.matchDate)}
                </span>
              </div>
            </div>

            <div className="grid grid-cols-1 items-center gap-4 rounded-2xl bg-canvas-deep px-6 py-6 text-center sm:grid-cols-3">
              <div>
                {match.homeShortCode && (
                  <span className="font-numeric inline-block rounded-lg bg-surface px-2.5 py-0.5 text-xs font-semibold text-muted">
                    {match.homeShortCode}
                  </span>
                )}
                <h1 className="font-display mt-2 text-xl font-bold text-accent">
                  {match.homeName}
                </h1>
                {match.winner === 'HOME' && (
                  <span className="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-positive">
                    <Trophy className="h-3.5 w-3.5" /> Zwycięzca
                  </span>
                )}
              </div>

              <div className="flex flex-col items-center justify-center">
                {match.homeScore !== null && match.awayScore !== null ? (
                  <div className="font-numeric text-4xl font-bold tracking-wider text-accent">
                    {match.homeScore}{' '}
                    <span className="text-muted">:</span> {match.awayScore}
                  </div>
                ) : (
                  <span className="font-display text-2xl font-bold text-muted">
                    VS
                  </span>
                )}
                {match.winner === 'DRAW' && (
                  <span className="mt-1 text-xs font-medium text-text-secondary">
                    Remis
                  </span>
                )}
                {hockeyResultSubtitle && (
                  <span className="mt-1 text-xs font-medium text-warning">
                    {hockeyResultSubtitle}
                  </span>
                )}
              </div>

              <div>
                {match.awayShortCode && (
                  <span className="font-numeric inline-block rounded-lg bg-surface px-2.5 py-0.5 text-xs font-semibold text-muted">
                    {match.awayShortCode}
                  </span>
                )}
                <h2 className="font-display mt-2 text-xl font-bold text-accent">
                  {match.awayName}
                </h2>
                {match.winner === 'AWAY' && (
                  <span className="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-positive">
                    <Trophy className="h-3.5 w-3.5" /> Zwycięzca
                  </span>
                )}
              </div>
            </div>

            {/* Kursy bukmacherskie (czysty widok bukmacherski bez prawdopodobieństw) */}
            <div className="mt-5">
              <div className="mb-2.5 flex items-center justify-between text-xs">
                <span className="font-semibold tracking-wider text-muted uppercase">
                  Kursy bukmacherskie ({hasDrawMarket ? 'Rynek 1X2' : 'Rynek 12'})
                </span>
                {existingBet && (
                  <span className="inline-flex items-center gap-1 font-semibold text-positive">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Postawiłeś typ {formatSelectionShort(existingBet.betSelection)} po kursie{' '}
                    {formatOdds(existingBet.oddsTaken)}
                  </span>
                )}
              </div>

              {hasAnyOdds ? (
                <div className="flex flex-col gap-3 sm:flex-row">
                  {renderOddsCard('HOME', match.homeName, '1', match.oddsHome)}
                  {hasDrawMarket &&
                    renderOddsCard('DRAW', 'Remis', 'X', match.oddsDraw)}
                  {renderOddsCard('AWAY', match.awayName, '2', match.oddsAway)}
                </div>
              ) : (
                <div className="rounded-xl border border-dashed border-muted/35 bg-canvas-deep/60 p-4 text-center text-sm text-text-secondary">
                  Kursy na to spotkanie nie są jeszcze dostępne.
                </div>
              )}
            </div>
          </Card>

          {/* Polimorficzne szczegóły dla 5 sportów */}
          <MatchDetailsSections match={match} />
        </div>

        {/* Prawa kolumna — Kupon */}
        <aside className="lg:sticky lg:top-22 lg:col-span-4">
          <BetSlipPanel />
        </aside>
      </div>
    </div>
  );
}
