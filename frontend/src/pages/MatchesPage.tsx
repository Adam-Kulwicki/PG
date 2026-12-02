import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Filter,
  Flame,
  Receipt,
  RefreshCw,
  Search,
  Trophy,
  X,
} from 'lucide-react';
import { BetSlipPanel } from '../components/matches/BetSlipPanel';
import {
  LeagueOddsGroup,
  type LeagueGroupData,
} from '../components/matches/LeagueOddsGroup';
import {
  POPULAR_LEAGUES,
  SPORTS_TREE,
} from '../components/matches/sportsbookCatalog';
import { SportsbookSidebar } from '../components/matches/SportsbookSidebar';
import {
  Button,
  EmptyState,
  Input,
  LoadingState,
  PaginationControls,
} from '../components/ui/Primitives';
import { useAuth } from '../context/AuthContext';
import { useBetSlip } from '../context/BetSlipContext';
import type { UserBetRecord } from '../domain/types';
import { useMatches, useMyBets } from '../hooks/useBackendQueries';
import { toUtcRangeBoundary } from '../utils/date';
import { formatOdds } from '../utils/decimal';

const PAGE_SIZE = 40;

const STATUS_TABS = [
  { code: 'SCHEDULED', label: 'Oferta', isLive: false },
  { code: 'LIVE', label: 'Na żywo', isLive: true },
  { code: 'FINISHED', label: 'Wyniki', isLive: false },
  { code: '', label: 'Wszystkie', isLive: false },
];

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
  const [isMobileFiltersOpen, setMobileFiltersOpen] = useState<boolean>(false);
  const [offset, setOffset] = useState<number>(0);

  const queryFilter = useMemo(
    () => ({
      sport: sport || undefined,
      competition: competition.trim() || undefined,
      status: status || undefined,
      season: season.trim() || undefined,
      dateFrom: toUtcRangeBoundary(dateFrom, 'start'),
      dateTo: toUtcRangeBoundary(dateTo, 'end'),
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
    isPlaceholderData,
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

  // Grupowanie spotkań według rozgrywek (klasyczny układ bukmacherski)
  const groupedLeagues = useMemo<LeagueGroupData[]>(() => {
    const map = new Map<string, LeagueGroupData>();
    for (const match of visibleMatches) {
      const key = `${match.sport}::${match.competitionCode}::${match.season}`;
      const existing = map.get(key);
      if (existing) {
        existing.matches.push(match);
        if (match.oddsDraw !== null) {
          existing.hasDrawMarket = true;
        }
      } else {
        map.set(key, {
          key,
          sport: match.sport,
          competitionCode: match.competitionCode,
          competitionName: match.competitionName,
          season: match.season,
          hasDrawMarket:
            match.sport.toUpperCase() === 'FOOTBALL' || match.oddsDraw !== null,
          matches: [match],
        });
      }
    }
    return Array.from(map.values());
  }, [visibleMatches]);

  const handleSelectSport = (nextSport: string, nextCompetition = '') => {
    setSport(nextSport);
    setCompetition(nextCompetition);
    setOffset(0);
    setMobileFiltersOpen(false);
    // Przy zmianie sportu/ligi wracamy na górę listy, aby skrócona strona nie wypchnęła sticky panelu pod nagłówek.
    window.scrollTo(0, 0);
  };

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
    window.scrollTo(0, 0);
  };

  const sidebarProps = {
    filters: {
      sport,
      competition,
      season,
      dateFrom,
      dateTo,
      onlyWithOdds,
    },
    onSelectSport: handleSelectSport,
    onChangeSeason: (val: string) => {
      setSeason(val);
      setOffset(0);
      window.scrollTo(0, 0);
    },
    onChangeDateRange: (from: string, to: string) => {
      setDateFrom(from);
      setDateTo(to);
      setOffset(0);
      window.scrollTo(0, 0);
    },
    onToggleOnlyWithOdds: (checked: boolean) => {
      setOnlyWithOdds(checked);
      window.scrollTo(0, 0);
    },
    onReset: resetFilters,
  };

  return (
    <div>
      {/* Mobilny i tabletowy pasek szybkiego wyboru dyscyplin (< xl) */}
      <div className="mb-4 flex items-center gap-2 overflow-x-auto pb-1 xl:hidden">
        <Button
          variant="secondary"
          size="sm"
          className="shrink-0"
          onClick={() => setMobileFiltersOpen(true)}
        >
          <Filter className="h-3.5 w-3.5 text-brand-orange" />
          Ligi i filtry
        </Button>
        <button
          type="button"
          onClick={() => handleSelectSport('', '')}
          className={`shrink-0 cursor-pointer rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
            sport === '' && competition === ''
              ? 'brand-cta font-bold'
              : 'border border-brand-grape/60 bg-surface text-text-secondary'
          }`}
        >
          Wszystkie
        </button>
        {SPORTS_TREE.map((item) => (
          <button
            key={item.code}
            type="button"
            onClick={() => handleSelectSport(item.code, '')}
            className={`shrink-0 cursor-pointer rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
              sport === item.code && !competition
                ? 'brand-cta font-bold'
                : 'border border-brand-grape/60 bg-surface text-text-secondary'
            }`}
          >
            {item.label}
          </button>
        ))}
        {POPULAR_LEAGUES.slice(0, 4).map((league) => (
          <button
            key={league.code}
            type="button"
            onClick={() => handleSelectSport(league.sport, league.code)}
            className={`font-numeric shrink-0 cursor-pointer rounded-xl px-2.5 py-1.5 text-xs font-semibold transition ${
              competition.toUpperCase() === league.code
                ? 'border border-brand-gold bg-brand-grape text-brand-gold'
                : 'border border-brand-grape/45 bg-canvas-deep text-text-secondary'
            }`}
          >
            {league.code}
          </button>
        ))}
      </div>

      {/* Klasyczny 3-kolumnowy układ bukmacherski: Lewy Sidebar | Tablica Kursów | Prawy Kupon */}
      <div className="flex min-h-[calc(100vh-6.75rem)] items-start gap-5">
        {/* KOLUMNA 1: Lewy pasek dyscyplin i popularnych lig (desktop xl+) */}
        <aside className="sidebar-scroll hidden w-[254px] shrink-0 xl:sticky xl:top-[5.5rem] xl:block xl:max-h-[calc(100vh-7rem)] xl:overflow-y-auto xl:overscroll-contain xl:pr-1.5">
          <SportsbookSidebar {...sidebarProps} />
        </aside>

        {/* KOLUMNA 2: Centralna tablica kursów */}
        <div className="min-h-[calc(100vh-6.75rem)] min-w-0 flex-1 space-y-4">
          {/* Kompaktowy baner bukmacherski z maskotką BANKRUT */}
          <section className="brand-hero relative overflow-hidden rounded-2xl shadow-lg shadow-canvas-deep/50">
            <div className="brand-top-ribbon h-[2px] w-full" />
            <div className="flex flex-col justify-between gap-4 px-5 py-4 sm:flex-row sm:items-center">
              <div className="flex items-center gap-4">
                <img
                  src="/bankrut-logo.png"
                  alt="Maskotka BANKRUT"
                  className="logo-glow h-16 w-16 shrink-0 object-contain sm:h-18 sm:w-18"
                />
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center gap-1 rounded-full border border-brand-gold/45 bg-brand-gold/12 px-2 py-0.5 text-[10px] font-bold text-brand-gold uppercase">
                      <Flame className="h-3 w-3 text-brand-orange" />
                      Oferta bukmacherska
                    </span>
                    {competition && (
                      <span className="font-numeric rounded-full bg-brand-grape px-2 py-0.5 text-[10px] font-bold text-accent">
                        Liga: {competition.toUpperCase()}
                      </span>
                    )}
                  </div>
                  <h1 className="font-display mt-1 text-xl font-bold tracking-tight text-accent sm:text-2xl">
                    Zakłady Sportowe
                  </h1>
                  <p className="text-xs text-text-secondary">
                    Obstawiaj wirtualny bankroll i sprawdź swoją pozycję w{' '}
                    <Link
                      to="/leaderboards"
                      className="inline-flex items-center gap-1 font-semibold text-brand-gold hover:underline"
                    >
                      <Trophy className="h-3 w-3" />
                      Rankingu
                    </Link>
                    .
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 self-end sm:self-center">
                <span className="font-numeric rounded-xl border border-brand-grape/70 bg-canvas-deep/75 px-3 py-1.5 text-xs text-text-secondary">
                  Mecze: <strong className="text-brand-gold">{visibleMatches.length}</strong>
                </span>
                <Button
                  variant="secondary"
                  size="sm"
                  isLoading={isFetching && !isLoading}
                  onClick={() => void refetch()}
                >
                  <RefreshCw className="h-3.5 w-3.5 text-brand-gold" />
                  Odśwież
                </Button>
              </div>
            </div>
          </section>

          {/* Pasek statusów (Oferta / Na żywo / Wyniki / Wszystkie) + wyszukiwarka */}
          <div className="panel-border flex flex-col gap-3 rounded-2xl bg-surface p-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap gap-1 rounded-xl border border-brand-grape/55 bg-canvas-deep p-1">
              {STATUS_TABS.map((tab) => {
                const isActive = status === tab.code;
                return (
                  <button
                    key={tab.code || 'all-status'}
                    type="button"
                    onClick={() => {
                      setStatus(tab.code);
                      setOffset(0);
                      window.scrollTo(0, 0);
                    }}
                    className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                      isActive
                        ? tab.isLive
                          ? 'bg-brand-terracotta text-accent shadow-sm'
                          : 'brand-cta font-bold'
                        : 'text-text-secondary hover:text-accent'
                    }`}
                  >
                    {tab.isLive && (
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          isActive
                            ? 'animate-pulse bg-accent'
                            : 'bg-brand-terracotta'
                        }`}
                      />
                    )}
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <div className="relative flex-1 sm:max-w-xs">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-muted" />
              <Input
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="Szukaj drużyny, zawodnika, ligi..."
                className="py-1.5 pl-9 text-xs"
              />
            </div>
          </div>

          {/* Grupowane tabele kursów według rozgrywek */}
          <div
            className={`min-h-[420px] transition-opacity duration-150 ${
              isPlaceholderData ? 'opacity-60' : 'opacity-100'
            }`}
          >
            {isLoading ? (
              <LoadingState label="Pobieranie tablicy kursów..." />
            ) : isError ? (
              <EmptyState
                title="Nie udało się pobrać oferty meczów"
                description={
                  error instanceof Error
                    ? error.message
                    : 'Sprawdź czy serwer backendu odpowiada.'
                }
                action={
                  <Button variant="secondary" onClick={() => void refetch()}>
                    Spróbuj ponownie
                  </Button>
                }
              />
            ) : groupedLeagues.length === 0 ? (
              <EmptyState
                title="Brak spotkań dla wybranych filtrów"
                description="Wybierz inną dyscyplinę, rozgrywki lub przełącz zakładkę statusu (np. Wyniki / Wszystkie)."
                action={
                  <Button variant="secondary" onClick={resetFilters}>
                    Wyczyść filtry
                  </Button>
                }
              />
            ) : (
              <div className="space-y-4">
                {groupedLeagues.map((group) => (
                  <LeagueOddsGroup
                    key={group.key}
                    group={group}
                    myBetsByMatchId={myBetsByMatchId}
                  />
                ))}
                <PaginationControls
                  offset={offset}
                  limit={PAGE_SIZE}
                  hasNextPage={hasNextPage}
                  onChangeOffset={(nextOffset) => {
                    setOffset(nextOffset);
                    window.scrollTo(0, 0);
                  }}
                />
              </div>
            )}
          </div>
        </div>

        {/* KOLUMNA 3: Prawy przyklejony Kupon / Moje zakłady (desktop lg+) */}
        <aside className="sidebar-scroll hidden w-[332px] shrink-0 lg:sticky lg:top-[5.5rem] lg:block lg:max-h-[calc(100vh-7rem)] lg:overflow-y-auto lg:overscroll-contain lg:pr-1 xl:w-[348px]">
          <div className="pb-4">
            <BetSlipPanel />
          </div>
        </aside>
      </div>

      {/* Mobilny drawer lewego paska filtrów (< xl) */}
      {isMobileFiltersOpen && (
        <div className="fixed inset-0 z-50 flex bg-canvas-deep/80 backdrop-blur-sm xl:hidden">
          <div className="sidebar-scroll h-full w-full max-w-xs overflow-y-auto overscroll-contain bg-canvas p-4 pb-8 shadow-2xl">
            <div className="mb-3 flex items-center justify-between border-b border-brand-grape/60 pb-2.5">
              <span className="font-display text-sm font-bold text-accent">
                Dyscypliny i filtry
              </span>
              <button
                type="button"
                onClick={() => setMobileFiltersOpen(false)}
                className="rounded-lg p-1.5 text-muted hover:text-accent"
                aria-label="Zamknij filtry"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <SportsbookSidebar {...sidebarProps} />
          </div>
          <div
            className="flex-1"
            onClick={() => setMobileFiltersOpen(false)}
          />
        </div>
      )}

      {/* Mobilny przycisk otwierający kupon (< lg) */}
      {draft && !isMobileDrawerOpen && (
        <button
          type="button"
          onClick={() => setMobileDrawerOpen(true)}
          className="brand-cta fixed right-4 bottom-4 left-4 z-40 flex items-center justify-between rounded-2xl px-4 py-3 text-sm font-bold shadow-2xl lg:hidden"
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

      {/* Mobilny drawer kuponu (< lg) */}
      {isMobileDrawerOpen && (
        <div className="fixed inset-0 z-50 flex items-end bg-canvas-deep/80 backdrop-blur-sm lg:hidden">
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
