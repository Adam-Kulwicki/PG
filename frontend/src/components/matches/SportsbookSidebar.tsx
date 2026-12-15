import { useState } from 'react';
import {
  Calendar,
  ChevronDown,
  ChevronRight,
  Flame,
  RotateCcw,
} from 'lucide-react';
import { Button, Input } from '../ui/Primitives';
import { POPULAR_LEAGUES, SPORTS_TREE } from './sportsbookCatalog';

export interface SportsbookFilterState {
  sport: string;
  competition: string;
  season: string;
  dateFrom: string;
  dateTo: string;
  onlyWithOdds: boolean;
}

interface SportsbookSidebarProps {
  filters: SportsbookFilterState;
  onSelectSport: (sport: string, competition?: string) => void;
  onChangeSeason: (season: string) => void;
  onChangeDateRange: (dateFrom: string, dateTo: string) => void;
  onToggleOnlyWithOdds: (checked: boolean) => void;
  onReset: () => void;
}

function formatYmd(date: Date): string {
  const y = date.getUTCFullYear();
  const m = String(date.getUTCMonth() + 1).padStart(2, '0');
  const d = String(date.getUTCDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function SportsbookSidebar({
  filters,
  onSelectSport,
  onChangeSeason,
  onChangeDateRange,
  onToggleOnlyWithOdds,
  onReset,
}: SportsbookSidebarProps) {
  const [expandedSports, setExpandedSports] = useState<Record<string, boolean>>({
    FOOTBALL: true,
    BASKETBALL: true,
    TENNIS: false,
    CS2: false,
    HOCKEY: false,
  });

  const toggleExpand = (sportCode: string) => {
    setExpandedSports((prev) => ({ ...prev, [sportCode]: !prev[sportCode] }));
  };

  const applyTimePreset = (daysAhead: number | null) => {
    if (daysAhead === null) {
      onChangeDateRange('', '');
      return;
    }
    const today = new Date();
    const end = new Date(today.getTime() + daysAhead * 86_400_000);
    onChangeDateRange(formatYmd(today), formatYmd(end));
  };

  const hasActiveFilters = Boolean(
    filters.sport ||
      filters.competition ||
      filters.season ||
      filters.dateFrom ||
      filters.dateTo ||
      filters.onlyWithOdds
  );

  return (
    <div className="space-y-3 pb-4">
      {/* Sekcja 1: Popularne rozgrywki */}
      <div className="panel-border overflow-hidden rounded-2xl bg-surface shadow-sm shadow-canvas-deep/35">
        <div className="flex items-center justify-between border-b border-brand-grape/60 bg-canvas-deep/80 px-3.5 py-2.5">
          <span className="flex items-center gap-1.5 text-[11px] font-bold tracking-wider text-brand-gold uppercase">
            <Flame className="h-3.5 w-3.5 text-brand-orange" />
            Popularne ligi
          </span>
          <button
            type="button"
            disabled={!hasActiveFilters}
            onClick={onReset}
            title="Resetuj filtry"
            className={`inline-flex cursor-pointer items-center gap-1 text-[10px] font-medium text-text-secondary transition-opacity hover:text-brand-gold ${
              hasActiveFilters ? 'opacity-100' : 'pointer-events-none opacity-0'
            }`}
          >
            <RotateCcw className="h-3 w-3" />
            Reset
          </button>
        </div>

        <div className="divide-y divide-brand-grape/25 p-1.5">
          {POPULAR_LEAGUES.map((league) => {
            const isSelected =
              filters.competition.toUpperCase() === league.code;
            return (
              <button
                key={league.code}
                type="button"
                onClick={() =>
                  onSelectSport(
                    league.sport,
                    isSelected ? '' : league.code
                  )
                }
                className={`flex w-full cursor-pointer items-center justify-between rounded-xl px-2.5 py-2 text-left text-xs transition ${
                  isSelected
                    ? 'bg-brand-grape/80 font-semibold text-brand-gold'
                    : 'text-text-secondary hover:bg-canvas-deep/70 hover:text-accent'
                }`}
              >
                <span className="truncate">{league.name}</span>
                <span
                  className={`font-numeric rounded px-1.5 py-0.5 text-[10px] font-bold ${
                    isSelected
                      ? 'brand-cta'
                      : 'bg-canvas-deep text-muted'
                  }`}
                >
                  {league.code}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Sekcja 2: Drzewo dyscyplin (A–Z) */}
      <div className="panel-border overflow-hidden rounded-2xl bg-surface shadow-sm shadow-canvas-deep/35">
        <div className="border-b border-brand-grape/60 bg-canvas-deep/80 px-3.5 py-2.5">
          <span className="text-[11px] font-bold tracking-wider text-text-secondary uppercase">
            Dyscypliny
          </span>
        </div>

        <div className="p-1.5 space-y-0.5">
          <button
            type="button"
            onClick={() => onSelectSport('', '')}
            className={`flex w-full cursor-pointer items-center justify-between rounded-xl px-2.5 py-2 text-xs font-semibold transition ${
              filters.sport === '' && filters.competition === ''
                ? 'brand-cta font-bold'
                : 'text-text-secondary hover:bg-canvas-deep/70 hover:text-accent'
            }`}
          >
            <span>Wszystkie dyscypliny</span>
          </button>

          {SPORTS_TREE.map((sportItem) => {
            const Icon = sportItem.icon;
            const isSportActive = filters.sport === sportItem.code;
            const isExpanded = Boolean(expandedSports[sportItem.code]);

            return (
              <div key={sportItem.code} className="space-y-0.5">
                <div className="flex items-center gap-0.5">
                  <button
                    type="button"
                    onClick={() => onSelectSport(sportItem.code, '')}
                    className={`flex flex-1 cursor-pointer items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs font-medium transition ${
                      isSportActive && !filters.competition
                        ? 'bg-brand-grape text-brand-gold font-semibold'
                        : isSportActive
                          ? 'bg-brand-grape/45 text-accent'
                          : 'text-text-secondary hover:bg-canvas-deep/70 hover:text-accent'
                    }`}
                  >
                    <Icon
                      className={`h-3.5 w-3.5 shrink-0 ${
                        isSportActive ? 'text-brand-gold' : 'text-muted'
                      }`}
                    />
                    <span className="truncate">{sportItem.label}</span>
                  </button>

                  {sportItem.leagues.length > 0 && (
                    <button
                      type="button"
                      onClick={() => toggleExpand(sportItem.code)}
                      aria-label={`Rozwiń ligi dla ${sportItem.label}`}
                      className="cursor-pointer rounded-lg p-1.5 text-muted transition hover:bg-canvas-deep hover:text-accent"
                    >
                      {isExpanded ? (
                        <ChevronDown className="h-3.5 w-3.5" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5" />
                      )}
                    </button>
                  )}
                </div>

                {isExpanded && sportItem.leagues.length > 0 && (
                  <div className="ml-4 space-y-0.5 border-l border-brand-grape/60 pl-2">
                    {sportItem.leagues.map((league) => {
                      const isLeagueActive =
                        filters.competition.toUpperCase() === league.code;
                      return (
                        <button
                          key={league.code}
                          type="button"
                          onClick={() =>
                            onSelectSport(
                              league.sport,
                              isLeagueActive ? '' : league.code
                            )
                          }
                          className={`flex w-full cursor-pointer items-center justify-between rounded-lg px-2 py-1.5 text-left text-[11px] transition ${
                            isLeagueActive
                              ? 'bg-brand-gold/15 font-semibold text-brand-gold'
                              : 'text-text-secondary hover:bg-canvas-deep/60 hover:text-accent'
                          }`}
                        >
                          <span className="truncate">{league.name}</span>
                          <span className="font-numeric text-[10px] text-muted">
                            {league.code}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Sekcja 3: Czas i opcje oferty */}
      <div className="panel-border overflow-hidden rounded-2xl bg-surface shadow-sm shadow-canvas-deep/35">
        <div className="flex items-center gap-1.5 border-b border-brand-grape/60 bg-canvas-deep/80 px-3.5 py-2.5">
          <Calendar className="h-3.5 w-3.5 text-brand-orange" />
          <span className="text-[11px] font-bold tracking-wider text-text-secondary uppercase">
            Zakres oferty
          </span>
        </div>

        <div className="space-y-3 p-3">
          <div className="grid grid-cols-2 gap-1.5">
            {[
              { label: 'Wszystkie', days: null },
              { label: 'Dziś', days: 0 },
              { label: '3 dni', days: 3 },
              { label: '7 dni', days: 7 },
            ].map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={() => applyTimePreset(preset.days)}
                className="cursor-pointer rounded-lg border border-brand-grape/60 bg-canvas-deep px-2 py-1.5 text-[11px] font-medium text-text-secondary transition hover:border-brand-gold/70 hover:text-brand-gold"
              >
                {preset.label}
              </button>
            ))}
          </div>

          <div className="space-y-2">
            <div>
              <label className="mb-1 block text-[10px] text-muted uppercase">
                Od daty
              </label>
              <Input
                type="date"
                value={filters.dateFrom}
                onChange={(e) =>
                  onChangeDateRange(e.target.value, filters.dateTo)
                }
                className="py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[10px] text-muted uppercase">
                Do daty
              </label>
              <Input
                type="date"
                value={filters.dateTo}
                onChange={(e) =>
                  onChangeDateRange(filters.dateFrom, e.target.value)
                }
                className="py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-[10px] text-muted uppercase">
                Sezon
              </label>
              <Input
                value={filters.season}
                onChange={(e) => onChangeSeason(e.target.value)}
                placeholder="np. 2026-2027"
                className="py-1.5 text-xs"
              />
            </div>
          </div>

          <label className="flex cursor-pointer items-center gap-2 border-t border-brand-grape/40 pt-2.5 text-xs text-text-secondary">
            <input
              type="checkbox"
              checked={filters.onlyWithOdds}
              onChange={(e) => onToggleOnlyWithOdds(e.target.checked)}
              className="h-4 w-4 rounded border-muted bg-canvas-deep accent-brand-gold"
            />
            Tylko mecze z kursami
          </label>

          <Button
            variant="ghost"
            size="sm"
            className="w-full"
            disabled={!hasActiveFilters}
            onClick={onReset}
          >
            Wyczyść wszystkie filtry
          </Button>
        </div>
      </div>
    </div>
  );
}
