import { useMemo, useState } from 'react';
import { Filter, Receipt, RefreshCw, Search, X } from 'lucide-react';
import { BetSlipPanel } from '../components/matches/BetSlipPanel';
import { MatchCard } from '../components/matches/MatchCard';
import {
  Button,
  Card,
  EmptyState,
  Input,
  LoadingState,
  PaginationControls,
  Select,
} from '../components/ui/Primitives';
import { useAuth } from '../context/AuthContext';
import { useBetSlip } from '../context/BetSlipContext';
import type { UserBetRecord } from '../domain/types';
import { useMatches, useMyBets } from '../hooks/useBackendQueries';
import { toUtcRangeBoundary } from '../utils/date';
import { formatOdds } from '../utils/decimal';

const PAGE_SIZE = 30;

const SPORT_TABS = [
  { code: '', label: 'Wszystkie sporty' },
  { code: 'FOOTBALL', label: 'Piłka nożna' },
  { code: 'BASKETBALL', label: 'Koszykówka' },
  { code: 'TENNIS', label: 'Tenis' },
  { code: 'CS2', label: 'CS2' },
];

const STATUS_TABS = [
  { code: 'SCHEDULED', label: 'Nadchodzące' },
  { code: 'LIVE', label: 'Na żywo' },
  { code: 'FINISHED', label: 'Zakończone' },
  { code: '', label: 'Wszystkie' },
];

const COMPETITION_SUGGESTIONS: Record<string, string[]> = {
  '': ['PL', 'PD', 'BL1', 'SA', 'FL1', 'NBA', 'ATP', 'WTA'],
  FOOTBALL: ['PL', 'PD', 'BL1', 'SA', 'FL1'],
  BASKETBALL: ['NBA', 'EUROLEAGUE'],
  TENNIS: ['ATP', 'WTA'],
  CS2: [],
};

export function MatchesPage() {
  const { isAuthenticated } = useAuth();
  const { draft, isMobileDrawerOpen, setMobileDrawerOpen } = useBetSlip();

  const [sport, setSport] = useState<string>('');
  const [status, setStatus] = useState<string>('SCHEDULED');
  const [competition, setCompetition] = useState<string>('');
  const [season, setSeason] = useState<string>('');
  const [dateFrom, setDateFrom] = useState<string>('');
  const [dateTo, setDateTo] = useState<string>('');
  const [searchText, setSearchText] = useState<string>('');
  const [onlyWithOdds, setOnlyWithOdds] = useState<boolean>(false);
  const [showAdvancedFilters, setShowAdvancedFilters] = useState<boolean>(false);
  const [offset, setOffset] = useState<number>(0);

  const queryFilter = useMemo(
    () => ({
      sport: sport || undefined,
      competition: competition.trim() || undefined,
      status: status || undefined,
      season: season.trim() || undefined,
      dateFrom: toUtcRangeBoundary(dateFrom, 'start'),
      dateTo: toUtcRangeBoundary(dateTo, 'end'),
      // Pobieramy PAGE_SIZE + 1, aby określić, czy istnieje kolejna strona wyników.
      limit: PAGE_SIZE + 1,
      offset,
    }),
    [sport, competition, status, season, dateFrom, dateTo, offset]
  );

  const {
    data: rawMatches,
    isLoading,
    isError,
    error,
    refetch,
    isFetching,
  } = useMatches(queryFilter);

  const { data: myBets } = useMyBets({ limit: 500 }, isAuthenticated);

  const myBetsByMatchId = useMemo(() => {
    const map = new Map<number, UserBetRecord>();
    for (const bet of myBets ?? []) {
      map.set(bet.matchId, bet);
    }
    return map;
  }, [myBets]);

  const hasNextPage = (rawMatches?.length ?? 0) > PAGE_SIZE;

  const visibleMatches = useMemo(() => {
    const pageSlice = (rawMatches ?? []).slice(0, PAGE_SIZE);
    const normalizedSearch = searchText.trim().toLowerCase();

    return pageSlice.filter((match) => {
      if (onlyWithOdds && (match.oddsHome === null || match.oddsAway === null)) {
        return false;
      }
      if (!normalizedSearch) {
        return true;
      }
      return (
        match.homeName.toLowerCase().includes(normalizedSearch) ||
        match.awayName.toLowerCase().includes(normalizedSearch) ||
        match.competitionName.toLowerCase().includes(normalizedSearch) ||
        match.competitionCode.toLowerCase().includes(normalizedSearch) ||
        (match.homeShortCode?.toLowerCase().includes(normalizedSearch) ?? false) ||
        (match.awayShortCode?.toLowerCase().includes(normalizedSearch) ?? false)
      );
    });
  }, [rawMatches, searchText, onlyWithOdds]);

  const resetFilters = () => {
    setSport('');
    setStatus('SCHEDULED');
    setCompetition('');
    setSeason('');
    setDateFrom('');
    setDateTo('');
    setSearchText('');
    setOnlyWithOdds(false);
    setOffset(0);
  };

  const quickCompetitions = COMPETITION_SUGGESTIONS[sport] ?? [];

  return (
    <div className="space-y-6">
      {/* Nagłówek strony */}
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight text-accent sm:text-3xl">
            Zakłady Sportowe
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Aktualne kursy bukmacherskie dla piłki nożnej, koszykówki, tenisa oraz CS2.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setShowAdvancedFilters((prev) => !prev)}
          >
            <Filter className="h-4 w-4" />
            Filtry zaawansowane
          </Button>
          <Button
            variant="secondary"
            size="sm"
            isLoading={isFetching && !isLoading}
            onClick={() => void refetch()}
          >
            <RefreshCw className="h-4 w-4" />
            Odśwież
          </Button>
        </div>
      </div>

      {/* Główny układ: Lewa kolumna (filtry + mecze) + Prawa kolumna (Kupon) */}
      <div className="grid items-start gap-6 lg:grid-cols-12">
        <div className="space-y-4 lg:col-span-8">
          {/* Karta filtrów */}
          <Card className="space-y-4 p-4">
            {/* Dyscypliny */}
            <div className="flex flex-wrap gap-1.5">
              {SPORT_TABS.map((tab) => {
                const isActive = sport === tab.code;
                return (
                  <button
                    key={tab.code || 'all'}
                    type="button"
                    onClick={() => {
                      setSport(tab.code);
                      setCompetition('');
                      setOffset(0);
                    }}
                    className={`cursor-pointer rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                      isActive
                        ? 'bg-accent text-canvas shadow-sm'
                        : 'bg-canvas-deep text-text-secondary hover:text-accent'
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            {/* Status + wyszukiwarka + tylko z kursami */}
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex flex-wrap gap-1 rounded-xl bg-canvas-deep p-1">
                {STATUS_TABS.map((tab) => {
                  const isActive = status === tab.code;
                  return (
                    <button
                      key={tab.code || 'all-status'}
                      type="button"
                      onClick={() => {
                        setStatus(tab.code);
                        setOffset(0);
                      }}
                      className={`cursor-pointer rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                        isActive
                          ? 'bg-surface text-accent shadow-xs'
                          : 'text-text-secondary hover:text-accent'
                      }`}
                    >
                      {tab.label}
                    </button>
                  );
                })}
              </div>

              <div className="flex flex-1 items-center gap-2 sm:max-w-xs">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-muted" />
                  <Input
                    value={searchText}
                    onChange={(e) => setSearchText(e.target.value)}
                    placeholder="Szukaj drużyny lub ligi..."
                    className="pl-9"
                  />
                </div>
              </div>
            </div>

            {/* Szybkie rozgrywki i przełącznik "Tylko z kursami" */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-muted/20 pt-3">
              <div className="flex flex-wrap items-center gap-1.5">
                {quickCompetitions.length > 0 && (
                  <>
                    <span className="mr-1 text-[11px] font-medium text-muted">
                      Rozgrywki:
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setCompetition('');
                        setOffset(0);
                      }}
                      className={`cursor-pointer rounded-lg px-2 py-1 text-[11px] font-medium transition ${
                        competition === ''
                          ? 'bg-accent/20 text-accent'
                          : 'bg-canvas-deep text-text-secondary hover:text-accent'
                      }`}
                    >
                      Wszystkie
                    </button>
                    {quickCompetitions.map((code) => (
                      <button
                        key={code}
                        type="button"
                        onClick={() => {
                          setCompetition(competition === code ? '' : code);
                          setOffset(0);
                        }}
                        className={`font-numeric cursor-pointer rounded-lg px-2 py-1 text-[11px] font-medium transition ${
                          competition.toUpperCase() === code
                            ? 'bg-accent text-canvas'
                            : 'bg-canvas-deep text-text-secondary hover:text-accent'
                        }`}
                      >
                        {code}
                      </button>
                    ))}
                  </>
                )}
              </div>

              <label className="flex cursor-pointer items-center gap-2 text-xs text-text-secondary">
                <input
                  type="checkbox"
                  checked={onlyWithOdds}
                  onChange={(e) => setOnlyWithOdds(e.target.checked)}
                  className="h-4 w-4 rounded border-muted bg-canvas-deep accent-accent"
                />
                Tylko mecze z wystawionym kursem
              </label>
            </div>

            {/* Rozwijane filtry zaawansowane */}
            {showAdvancedFilters && (
              <div className="grid gap-3 border-t border-muted/20 pt-3 sm:grid-cols-2 lg:grid-cols-4">
                <div>
                  <label className="mb-1 block text-[11px] text-muted">
                    Kod rozgrywek (`competition`)
                  </label>
                  <Input
                    value={competition}
                    onChange={(e) => {
                      setCompetition(e.target.value);
                      setOffset(0);
                    }}
                    placeholder="np. PL, NBA, ATP"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-muted">
                    Sezon (`season`)
                  </label>
                  <Input
                    value={season}
                    onChange={(e) => {
                      setSeason(e.target.value);
                      setOffset(0);
                    }}
                    placeholder="np. 2026-2027"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-muted">
                    Od daty (UTC)
                  </label>
                  <Input
                    type="date"
                    value={dateFrom}
                    onChange={(e) => {
                      setDateFrom(e.target.value);
                      setOffset(0);
                    }}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-muted">
                    Do daty (UTC)
                  </label>
                  <Input
                    type="date"
                    value={dateTo}
                    onChange={(e) => {
                      setDateTo(e.target.value);
                      setOffset(0);
                    }}
                  />
                </div>
                <div className="sm:col-span-2 lg:col-span-4 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-muted">Status dodatkowy:</span>
                    <Select
                      value={status}
                      onChange={(e) => {
                        setStatus(e.target.value);
                        setOffset(0);
                      }}
                      className="w-44 py-1 text-xs"
                    >
                      <option value="">Wszystkie statusy</option>
                      <option value="SCHEDULED">SCHEDULED</option>
                      <option value="LIVE">LIVE</option>
                      <option value="FINISHED">FINISHED</option>
                      <option value="POSTPONED">POSTPONED</option>
                      <option value="CANCELLED">CANCELLED</option>
                    </Select>
                  </div>
                  <Button variant="ghost" size="sm" onClick={resetFilters}>
                    Resetuj filtry
                  </Button>
                </div>
              </div>
            )}
          </Card>

          {/* Lista meczów */}
          {isLoading ? (
            <LoadingState label="Pobieranie listy meczów i kursów..." />
          ) : isError ? (
            <EmptyState
              title="Nie udało się pobrać meczów"
              description={
                error instanceof Error
                  ? error.message
                  : 'Sprawdź czy serwer backendu działa pod adresem http://localhost:3000.'
              }
              action={
                <Button variant="secondary" onClick={() => void refetch()}>
                  Spróbuj ponownie
                </Button>
              }
            />
          ) : visibleMatches.length === 0 ? (
            <EmptyState
              title="Brak meczów dla wybranych filtrów"
              description="Zmień kryteria filtrowania, wybierz inną dyscyplinę albo przełącz zakładkę statusu spotkania."
              action={
                <Button variant="secondary" onClick={resetFilters}>
                  Wyczyść filtry
                </Button>
              }
            />
          ) : (
            <div className="space-y-3">
              {visibleMatches.map((match) => (
                <MatchCard
                  key={match.id}
                  match={match}
                  existingUserBet={myBetsByMatchId.get(match.id)}
                />
              ))}
              <PaginationControls
                offset={offset}
                limit={PAGE_SIZE}
                hasNextPage={hasNextPage}
                onChangeOffset={setOffset}
              />
            </div>
          )}
        </div>

        {/* Prawa kolumna — przyklejony kupon na desktopie */}
        <aside className="hidden lg:sticky lg:top-22 lg:col-span-4 lg:block">
          <BetSlipPanel />
        </aside>
      </div>

      {/* Mobilny przycisk otwierający kupon */}
      {draft && !isMobileDrawerOpen && (
        <button
          type="button"
          onClick={() => setMobileDrawerOpen(true)}
          className="fixed right-4 bottom-4 left-4 z-40 flex items-center justify-between rounded-2xl bg-accent px-4 py-3 text-sm font-semibold text-canvas shadow-2xl lg:hidden"
        >
          <span className="flex items-center gap-2">
            <Receipt className="h-4 w-4" />
            Kupon (1 zdarzenie)
          </span>
          <span className="font-numeric font-bold">
            Kurs {formatOdds(draft.odds)}
          </span>
        </button>
      )}

      {/* Mobilny drawer kuponu */}
      {isMobileDrawerOpen && (
        <div className="fixed inset-0 z-50 flex items-end bg-black/70 backdrop-blur-sm lg:hidden">
          <div className="max-h-[88vh] w-full overflow-y-auto rounded-t-3xl bg-canvas p-4">
            <div className="mb-2 flex justify-end">
              <button
                type="button"
                onClick={() => setMobileDrawerOpen(false)}
                className="rounded-lg p-1.5 text-muted hover:text-accent"
                aria-label="Zamknij kupon"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <BetSlipPanel />
          </div>
        </div>
      )}
    </div>
  );
}
