import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Crosshair,
  Dribbble,
  Snowflake,
  Trophy,
  Volleyball,
} from 'lucide-react';
import { useBetSlip } from '../../context/BetSlipContext';
import { formatSelectionShort, isMatchBettable } from '../../domain/odds';
import type { BetSelection, MatchItem, UserBetRecord } from '../../domain/types';
import { formatShortDateTime } from '../../utils/date';
import { formatOdds } from '../../utils/decimal';

export interface LeagueGroupData {
  key: string;
  sport: string;
  competitionCode: string;
  competitionName: string;
  season: string;
  hasDrawMarket: boolean;
  matches: MatchItem[];
}

interface LeagueOddsGroupProps {
  group: LeagueGroupData;
  myBetsByMatchId: Map<number, UserBetRecord>;
}

function getSportIcon(sport: string) {
  switch (sport.toUpperCase()) {
    case 'FOOTBALL':
      return Volleyball;
    case 'BASKETBALL':
      return Dribbble;
    case 'CS2':
      return Crosshair;
    case 'HOCKEY':
      return Snowflake;
    default:
      return Trophy;
  }
}

/**
 * Zwraca skrót dogrywki lub rzutów karnych (`OT` / `SO`) dla zakończonego meczu hokeja,
 * aby tablica kursów od razu wyróżniała spotkania rozstrzygnięte po czasie regulaminowym.
 */
function getHockeyExtraOutcomeTag(match: MatchItem): string | null {
  if (match.matchDetails.sportType !== 'hockey') {
    return null;
  }
  const normalizedOutcome = match.matchDetails.outcomeType?.toUpperCase();
  if (normalizedOutcome === 'OT' || normalizedOutcome === 'SO') {
    return normalizedOutcome;
  }
  return null;
}

/**
 * Klasyczna bukmacherska tabela kursów dla pojedynczych rozgrywek (w stylu STS / Fortuna / Betclic):
 * wspólny nagłówek ligi z wyrównanymi kolumnami `1 / X / 2` (lub `1 / 2`) oraz kompaktowe wiersze spotkań.
 */
export function LeagueOddsGroup({
  group,
  myBetsByMatchId,
}: LeagueOddsGroupProps) {
  const [isCollapsed, setCollapsed] = useState(false);
  const { draft, selectOutcome, setMobileDrawerOpen } = useBetSlip();
  const SportIcon = getSportIcon(group.sport);

  const renderOddsCell = (
    match: MatchItem,
    selection: BetSelection,
    oddsValue: number | null,
    existingBet?: UserBetRecord
  ) => {
    const canBet = isMatchBettable(match) && !existingBet;
    const isSelected =
      draft?.match.id === match.id && draft?.selection === selection;
    const isPicked = existingBet?.betSelection === selection;
    const isWinner = match.status === 'FINISHED' && match.winner === selection;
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
        className={`font-numeric flex h-10 w-full items-center justify-center rounded-lg border text-sm font-bold transition-colors duration-150 ${
          isSelected
            ? 'brand-cta border-brand-gold'
            : isPicked
              ? 'border-positive/60 bg-positive/15 text-positive'
              : isWinner
                ? 'border-brand-gold/55 bg-brand-grape/70 text-brand-gold'
                : isClickable
                  ? 'cursor-pointer border-brand-grape/80 bg-canvas-deep text-brand-gold hover:border-brand-gold hover:bg-brand-grape/75'
                  : 'cursor-default border-brand-grape/35 bg-canvas-deep/50 text-muted/70'
        }`}
      >
        {formatOdds(oddsValue)}
      </button>
    );
  };

  return (
    <section className="league-section-opt panel-border overflow-hidden rounded-2xl bg-surface shadow-sm shadow-canvas-deep/35">
      {/* Nagłówek ligi z kolumnami 1 / X / 2 */}
      <div className="flex items-center justify-between gap-3 border-b border-brand-grape/70 bg-gradient-to-r from-surface-elevated via-surface-elevated to-canvas-deep px-4 py-2.5">
        <button
          type="button"
          onClick={() => setCollapsed((prev) => !prev)}
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-brand-grape/80 text-brand-gold">
            <SportIcon className="h-3.5 w-3.5" />
          </span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="font-display truncate text-sm font-bold text-accent">
                {group.competitionName}
              </h2>
              <span className="font-numeric rounded bg-canvas-deep px-1.5 py-0.5 text-[10px] font-semibold text-brand-gold">
                {group.competitionCode}
              </span>
              <span className="font-numeric hidden text-[11px] text-muted sm:inline">
                {group.season}
              </span>
            </div>
          </div>
          <span className="font-numeric ml-1 rounded-full bg-canvas-deep/80 px-2 py-0.5 text-[10px] text-text-secondary">
            {group.matches.length}
          </span>
          <ChevronDown
            className={`h-4 w-4 shrink-0 text-muted transition ${
              isCollapsed ? '-rotate-90' : ''
            }`}
          />
        </button>

        {/* Nagłówki kolumn kursowych (widoczne na md+) */}
        <div
          className={`hidden shrink-0 items-center gap-1.5 pr-8 text-center text-[11px] font-bold tracking-wider text-text-secondary md:grid ${
            group.hasDrawMarket
              ? 'w-[228px] grid-cols-3'
              : 'w-[152px] grid-cols-2'
          }`}
        >
          <span>1</span>
          {group.hasDrawMarket && <span>X</span>}
          <span>2</span>
        </div>
      </div>

      {/* Wiersze spotkań */}
      {!isCollapsed && (
        <div className="divide-y divide-brand-grape/35">
          {group.matches.map((match) => {
            const existingBet = myBetsByMatchId.get(match.id);
            const hasAnyOdds =
              match.oddsHome !== null && match.oddsAway !== null;
            const isLive = match.status === 'LIVE';
            const isFinished = match.status === 'FINISHED';
            const hockeyOutcomeTag = getHockeyExtraOutcomeTag(match);

            return (
              <div
                key={match.id}
                className={`flex flex-col gap-2.5 px-4 py-3 transition-colors hover:bg-surface-elevated/45 md:flex-row md:items-center md:gap-3 ${
                  isLive ? 'border-l-3 border-l-brand-terracotta bg-brand-terracotta/5' : ''
                }`}
              >
                {/* Kolumna 1: Data / LIVE + uczestnicy + wynik */}
                <Link
                  to={`/matches/${match.id}`}
                  className="group flex min-w-0 flex-1 items-center gap-3"
                >
                  {/* Czas / status */}
                  <div className="w-[74px] shrink-0 text-left">
                    {isLive ? (
                      <span className="inline-flex items-center gap-1 rounded-md border border-brand-terracotta/60 bg-brand-terracotta/20 px-1.5 py-0.5 text-[10px] font-bold text-negative">
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-terracotta" />
                        LIVE
                      </span>
                    ) : isFinished ? (
                      <span className="font-numeric block text-[11px] text-muted">
                        Koniec{hockeyOutcomeTag ? ` (${hockeyOutcomeTag})` : ''}
                        <span className="block text-[10px]">
                          {formatShortDateTime(match.matchDate)}
                        </span>
                      </span>
                    ) : (
                      <span className="font-numeric block text-[11px] leading-tight text-text-secondary">
                        {formatShortDateTime(match.matchDate)}
                      </span>
                    )}
                  </div>

                  {/* Drużyny + wynik */}
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5">
                        {match.homeShortCode && (
                          <span className="font-numeric hidden rounded bg-brand-grape/60 px-1.5 py-0.5 text-[10px] font-semibold text-text-secondary sm:inline">
                            {match.homeShortCode}
                          </span>
                        )}
                        <span
                          className={`truncate text-sm font-semibold transition group-hover:text-brand-gold ${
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
                          className={`font-numeric text-sm font-bold ${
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
                      <div className="flex min-w-0 items-center gap-1.5">
                        {match.awayShortCode && (
                          <span className="font-numeric hidden rounded bg-brand-grape/60 px-1.5 py-0.5 text-[10px] font-semibold text-text-secondary sm:inline">
                            {match.awayShortCode}
                          </span>
                        )}
                        <span
                          className={`truncate text-sm font-semibold transition group-hover:text-brand-gold ${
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
                          className={`font-numeric text-sm font-bold ${
                            match.winner === 'AWAY'
                              ? 'text-brand-gold'
                              : 'text-text-secondary'
                          }`}
                        >
                          {match.awayScore}
                        </span>
                      )}
                    </div>

                    {existingBet && (
                      <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-positive">
                        <CheckCircle2 className="h-3 w-3" />
                        Obstawiono typ {formatSelectionShort(existingBet.betSelection)} @{' '}
                        {formatOdds(existingBet.oddsTaken)}
                      </span>
                    )}
                  </div>
                </Link>

                {/* Kolumna 2: Wyrównane przyciski kursowe 1 / X / 2 */}
                <div className="flex shrink-0 items-center gap-2">
                  {hasAnyOdds ? (
                    <div
                      className={`grid flex-1 gap-1.5 md:flex-none ${
                        group.hasDrawMarket
                          ? 'grid-cols-3 md:w-[228px]'
                          : 'grid-cols-2 md:w-[152px]'
                      }`}
                    >
                      <div className="space-y-0.5">
                        <span className="block text-center text-[10px] font-semibold text-muted md:hidden">
                          1
                        </span>
                        {renderOddsCell(match, 'HOME', match.oddsHome, existingBet)}
                      </div>
                      {group.hasDrawMarket && (
                        <div className="space-y-0.5">
                          <span className="block text-center text-[10px] font-semibold text-muted md:hidden">
                            X
                          </span>
                          {renderOddsCell(match, 'DRAW', match.oddsDraw, existingBet)}
                        </div>
                      )}
                      <div className="space-y-0.5">
                        <span className="block text-center text-[10px] font-semibold text-muted md:hidden">
                          2
                        </span>
                        {renderOddsCell(match, 'AWAY', match.oddsAway, existingBet)}
                      </div>
                    </div>
                  ) : (
                    <div
                      className={`flex h-10 flex-1 items-center justify-center rounded-lg border border-dashed border-brand-grape/65 bg-canvas-deep/45 px-3 text-xs text-muted md:flex-none ${
                        group.hasDrawMarket ? 'md:w-[228px]' : 'md:w-[152px]'
                      }`}
                    >
                      Kursy wkrótce
                    </div>
                  )}

                  {/* Ikona przejścia do szczegółów meczu */}
                  <Link
                    to={`/matches/${match.id}`}
                    title="Szczegóły i statystyki spotkania"
                    className="flex h-10 w-7 shrink-0 items-center justify-center rounded-lg border border-transparent text-muted transition hover:border-brand-grape hover:bg-canvas-deep hover:text-brand-gold"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </Link>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
