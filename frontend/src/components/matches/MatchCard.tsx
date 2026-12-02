import { Link } from 'react-router-dom';
import { CheckCircle2, ChevronRight, Clock } from 'lucide-react';
import { useBetSlip } from '../../context/BetSlipContext';
import { formatSelectionShort, isMatchBettable } from '../../domain/odds';
import type { BetSelection, MatchItem, UserBetRecord } from '../../domain/types';
import { formatCountdownToMatch, formatShortDateTime } from '../../utils/date';
import { formatOdds } from '../../utils/decimal';
import { MatchStatusBadge, SportBadge } from '../ui/Primitives';

interface MatchCardProps {
  match: MatchItem;
  existingUserBet?: UserBetRecord;
}

export function MatchCard({ match, existingUserBet }: MatchCardProps) {
  const { draft, selectOutcome, setMobileDrawerOpen } = useBetSlip();
  const canBet = isMatchBettable(match) && !existingUserBet;
  const isFootball = match.sport.toUpperCase() === 'FOOTBALL';
  const hasDrawMarket = isFootball || match.oddsDraw !== null;
  const hasAnyOdds = match.oddsHome !== null && match.oddsAway !== null;
  const countdown =
    match.status === 'SCHEDULED'
      ? formatCountdownToMatch(match.matchDate)
      : null;

  // Pionowy akcent lewej krawędzi karty wskazujący stan spotkania
  const leftStatusStripe =
    match.status === 'LIVE'
      ? 'border-l-brand-terracotta'
      : match.status === 'SCHEDULED' && hasAnyOdds
        ? 'border-l-brand-gold'
        : 'border-l-brand-grape';

  const renderOddsButton = (
    selection: BetSelection,
    codeLabel: string,
    oddsValue: number | null
  ) => {
    const isSelected =
      draft?.match.id === match.id && draft?.selection === selection;
    const isPickedInExistingBet = existingUserBet?.betSelection === selection;
    const isWinnerOutcome =
      match.status === 'FINISHED' && match.winner === selection;
    const isClickable = canBet && oddsValue !== null;

    return (
      <button
        type="button"
        disabled={!isClickable}
        onClick={() => {
          if (oddsValue === null || !canBet) {
            return;
          }
          selectOutcome(match, selection, oddsValue);
          if (window.innerWidth < 1024) {
            setMobileDrawerOpen(true);
          }
        }}
        className={`flex min-w-[68px] flex-1 flex-col items-center justify-center rounded-xl border px-2.5 py-2 transition duration-150 sm:min-w-[78px] ${
          isSelected
            ? 'brand-cta border-brand-gold'
            : isPickedInExistingBet
              ? 'border-positive/60 bg-positive/15 text-positive'
              : isWinnerOutcome
                ? 'border-brand-gold/50 bg-brand-grape/60 text-accent'
                : isClickable
                  ? 'cursor-pointer border-brand-grape/80 bg-canvas-deep text-brand-gold hover:-translate-y-0.5 hover:border-brand-gold/80 hover:bg-brand-grape/65'
                  : 'cursor-default border-muted/20 bg-canvas-deep/50 text-muted'
        }`}
      >
        <span
          className={`text-[10px] font-semibold tracking-wider uppercase ${
            isSelected ? 'text-canvas-deep/80' : 'text-text-secondary'
          }`}
        >
          {codeLabel}
        </span>
        <span className="font-numeric mt-0.5 text-sm font-bold">
          {formatOdds(oddsValue)}
        </span>
      </button>
    );
  };

  return (
    <div
      className={`panel-border group rounded-2xl border-l-4 bg-surface/92 p-4 shadow-md shadow-canvas-deep/35 transition duration-150 hover:border-brand-gold/40 hover:bg-surface ${leftStatusStripe}`}
    >
      {/* Górny pasek: sport, rozgrywki, data/status */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <SportBadge sport={match.sport} />
          <span className="font-medium text-accent/90">
            {match.competitionName}
          </span>
          <span className="font-numeric text-[11px] text-muted">
            {match.competitionCode} · {match.season}
          </span>
        </div>

        <div className="flex items-center gap-2">
          {existingUserBet && (
            <span className="inline-flex items-center gap-1 rounded-full border border-positive/40 bg-positive/15 px-2.5 py-0.5 text-[11px] font-semibold text-positive">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Obstawiono ({formatSelectionShort(existingUserBet.betSelection)})
            </span>
          )}
          <MatchStatusBadge status={match.status} />
          <span className="font-numeric inline-flex items-center gap-1 text-[11px] text-text-secondary">
            <Clock className="h-3 w-3 text-brand-orange/80" />
            {formatShortDateTime(match.matchDate)}
            {countdown && (
              <span className="text-brand-gold/85">({countdown})</span>
            )}
          </span>
        </div>
      </div>

      {/* Główny wiersz: uczestnicy + wynik vs kursy bukmacherskie */}
      <div className="flex flex-col gap-3.5 md:flex-row md:items-center md:justify-between">
        <Link
          to={`/matches/${match.id}`}
          className="flex min-w-0 flex-1 items-center justify-between gap-4 rounded-xl border border-brand-grape/40 bg-canvas-deep/65 px-3.5 py-2.5 transition hover:border-brand-grape hover:bg-canvas-deep"
        >
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                {match.homeShortCode && (
                  <span className="font-numeric rounded bg-brand-grape/65 px-1.5 py-0.5 text-[10px] font-semibold text-accent">
                    {match.homeShortCode}
                  </span>
                )}
                <span
                  className={`truncate text-sm font-semibold ${
                    match.winner === 'HOME'
                      ? 'text-brand-gold'
                      : 'text-accent'
                  }`}
                >
                  {match.homeName}
                </span>
              </div>
              {match.homeScore !== null && (
                <span
                  className={`font-numeric text-base font-bold ${
                    match.winner === 'HOME'
                      ? 'text-brand-gold'
                      : 'text-text-secondary'
                  }`}
                >
                  {match.homeScore}
                </span>
              )}
            </div>

            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                {match.awayShortCode && (
                  <span className="font-numeric rounded bg-brand-grape/65 px-1.5 py-0.5 text-[10px] font-semibold text-accent">
                    {match.awayShortCode}
                  </span>
                )}
                <span
                  className={`truncate text-sm font-semibold ${
                    match.winner === 'AWAY'
                      ? 'text-brand-gold'
                      : 'text-accent'
                  }`}
                >
                  {match.awayName}
                </span>
              </div>
              {match.awayScore !== null && (
                <span
                  className={`font-numeric text-base font-bold ${
                    match.winner === 'AWAY'
                      ? 'text-brand-gold'
                      : 'text-text-secondary'
                  }`}
                >
                  {match.awayScore}
                </span>
              )}
            </div>
          </div>

          <ChevronRight className="h-4 w-4 shrink-0 text-muted transition group-hover:translate-x-0.5 group-hover:text-brand-gold" />
        </Link>

        {/* Sekcja kursów bukmacherskich (1 / X / 2 lub 1 / 2) */}
        <div className="flex shrink-0 items-center gap-2 md:min-w-[238px]">
          {hasAnyOdds ? (
            <>
              {renderOddsButton('HOME', '1', match.oddsHome)}
              {hasDrawMarket && renderOddsButton('DRAW', 'X', match.oddsDraw)}
              {renderOddsButton('AWAY', '2', match.oddsAway)}
            </>
          ) : (
            <div className="flex w-full items-center justify-center rounded-xl border border-dashed border-brand-grape/70 bg-canvas-deep/50 px-3 py-2.5 text-xs text-text-secondary">
              Kursy wkrótce
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
