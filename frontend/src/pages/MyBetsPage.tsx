import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { RefreshCw, Wallet } from 'lucide-react';
import { CHART_SERIES_COLORS } from '../components/charts/chartColors';
import {
  EquityCurveChart,
  type EquityChartPoint,
} from '../components/charts/EquityCurveChart';
import { MatchLabelLink } from '../components/ui/MatchLabelLink';
import {
  BetStatusBadge,
  Button,
  Card,
  EmptyState,
  LoadingState,
  PaginationControls,
} from '../components/ui/Primitives';
import { useAuth } from '../context/AuthContext';
import { formatSelectionShort } from '../domain/odds';
import type { BetStatus } from '../domain/types';
import { useMyBets } from '../hooks/useBackendQueries';
import { formatDateOnly, formatDateTime } from '../utils/date';
import {
  formatCurrency,
  formatOdds,
  formatRoi,
  formatSignedCurrency,
  roundToCents,
} from '../utils/decimal';

const PAGE_SIZE = 25;

const STATUS_FILTERS: { value: BetStatus | ''; label: string }[] = [
  { value: '', label: 'Wszystkie' },
  { value: 'PENDING', label: 'Oczekujące' },
  { value: 'WON', label: 'Wygrane' },
  { value: 'LOST', label: 'Przegrane' },
  { value: 'VOID', label: 'Zwroty' },
];

export function MyBetsPage() {
  const { user, isAuthenticated } = useAuth();
  const [statusFilter, setStatusFilter] = useState<BetStatus | ''>('');
  const [offset, setOffset] = useState<number>(0);

  const {
    data: pagedBets,
    isLoading,
    isFetching,
    refetch,
  } = useMyBets(
    {
      status: statusFilter,
      limit: PAGE_SIZE + 1,
      offset,
    },
    isAuthenticated
  );

  // Pełna lista kuponów do wiarygodnych statystyk KPI oraz wykresu krzywej portfela.
  const { data: allBets } = useMyBets({ limit: 500 }, isAuthenticated);

  const stats = useMemo(() => {
    const items = allBets ?? [];
    const settled = items.filter((b) => b.status !== 'PENDING');
    const won = items.filter((b) => b.status === 'WON').length;
    const pendingExposure = items
      .filter((b) => b.status === 'PENDING')
      .reduce((acc, b) => roundToCents(acc + b.stake), 0);
    const winRate = settled.length > 0 ? (won / settled.length) * 100 : 0;
    const netProfit = user ? user.currentBankroll - user.initialBankroll : 0;
    const roiPct =
      user && user.initialBankroll > 0
        ? (netProfit / user.initialBankroll) * 100
        : 0;

    return {
      totalBets: items.length,
      won,
      winRate,
      pendingExposure,
      netProfit,
      roiPct,
    };
  }, [allBets, user]);

  const equityData = useMemo<EquityChartPoint[]>(() => {
    if (!user || !allBets) {
      return [];
    }
    const settledChronological = [...allBets]
      .filter((b) => b.status !== 'PENDING')
      .sort(
        (a, b) =>
          new Date(a.settledAt ?? a.placedAt).getTime() -
          new Date(b.settledAt ?? b.placedAt).getTime()
      );

    if (settledChronological.length === 0) {
      return [];
    }

    let runningBankroll = user.initialBankroll;
    const points: EquityChartPoint[] = [
      { label: 'Start', bankroll: roundToCents(runningBankroll) },
    ];

    for (const bet of settledChronological) {
      runningBankroll = roundToCents(runningBankroll + bet.profitLoss);
      points.push({
        label: formatDateOnly(bet.settledAt ?? bet.placedAt),
        bankroll: runningBankroll,
      });
    }
    return points;
  }, [allBets, user]);

  if (!isAuthenticated || !user) {
    return (
      <EmptyState
        title="Zaloguj się, aby zobaczyć swoje kupony"
        description="Historia kuponów i portfel są dostępne po zalogowaniu na konto typera."
        action={
          <Link to="/auth?mode=login">
            <Button variant="primary">Zaloguj się</Button>
          </Link>
        }
      />
    );
  }

  const hasNextPage = (pagedBets?.length ?? 0) > PAGE_SIZE;
  const visibleBets = (pagedBets ?? []).slice(0, PAGE_SIZE);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-accent sm:text-3xl">
            Moje kupony i portfel
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Historia zakładów, rozliczenia oraz krzywa kapitału typera{' '}
            <strong className="text-accent">{user.username}</strong>.
          </p>
        </div>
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

      {/* KPI */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border-brand-gold/35 p-4">
          <span className="flex items-center gap-1.5 text-xs text-text-secondary">
            <Wallet className="h-3.5 w-3.5 text-brand-gold" />
            Aktualne saldo
          </span>
          <p className="font-numeric mt-1.5 text-2xl font-bold text-brand-gold">
            {formatCurrency(user.currentBankroll)}
          </p>
          <span className="font-numeric text-[11px] text-muted">
            Start: {formatCurrency(user.initialBankroll)}
          </span>
        </Card>

        <Card className="p-4">
          <span className="text-xs text-text-secondary">Zysk / strata netto</span>
          <p
            className={`font-numeric mt-1.5 text-2xl font-bold ${
              stats.netProfit > 0
                ? 'text-positive'
                : stats.netProfit < 0
                  ? 'text-negative'
                  : 'text-accent'
            }`}
          >
            {formatSignedCurrency(stats.netProfit)}
          </p>
          <span className="font-numeric text-[11px] text-text-secondary">
            ROI: {formatRoi(stats.roiPct)}
          </span>
        </Card>

        <Card className="p-4">
          <span className="text-xs text-text-secondary">Skuteczność</span>
          <p className="font-numeric mt-1.5 text-2xl font-bold text-accent">
            {stats.winRate.toFixed(1)}%
          </p>
          <span className="font-numeric text-[11px] text-muted">
            Wygrane: {stats.won} / Łącznie kuponów: {stats.totalBets}
          </span>
        </Card>

        <Card className="p-4">
          <span className="text-xs text-text-secondary">W grze (PENDING)</span>
          <p className="font-numeric mt-1.5 text-2xl font-bold text-warning">
            {formatCurrency(stats.pendingExposure)}
          </p>
          <span className="text-[11px] text-muted">
            Zamrożona stawka oczekująca na wynik
          </span>
        </Card>
      </div>

      {/* Wykres krzywej portfela */}
      <Card className="p-5">
        <h2 className="font-display mb-3 text-sm font-semibold tracking-wide text-muted uppercase">
          Krzywa kapitału (rozliczone kupony)
        </h2>
        <EquityCurveChart
          data={equityData}
          series={[
            {
              dataKey: 'bankroll',
              label: user.username,
              color: CHART_SERIES_COLORS[0],
            },
          ]}
          height={220}
        />
      </Card>

      {/* Tabela kuponów */}
      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-display text-base font-semibold text-accent">
            Lista kuponów
          </h2>
          <div className="flex flex-wrap gap-1 rounded-xl bg-canvas-deep p-1">
            {STATUS_FILTERS.map((tab) => (
              <button
                key={tab.value || 'all'}
                type="button"
                onClick={() => {
                  setStatusFilter(tab.value);
                  setOffset(0);
                }}
                className={`cursor-pointer rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  statusFilter === tab.value
                    ? 'brand-cta font-bold'
                    : 'text-text-secondary hover:text-accent'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {isLoading ? (
          <LoadingState label="Wczytywanie historii kuponów..." />
        ) : visibleBets.length === 0 ? (
          <EmptyState
            title="Brak kuponów w tej kategorii"
            description="Wybierz nadchodzący mecz w Zakładach Sportowych i postaw pierwszy kupon."
            action={
              <Link to="/">
                <Button variant="primary">Przejdź do Zakładów Sportowych</Button>
              </Link>
            }
          />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-muted/25 text-xs text-muted">
                    <th className="py-2.5 pr-4 font-medium">Mecz</th>
                    <th className="px-3 py-2.5 font-medium">Typ</th>
                    <th className="font-numeric px-3 py-2.5 text-right font-medium">
                      Kurs
                    </th>
                    <th className="font-numeric px-3 py-2.5 text-right font-medium">
                      Stawka
                    </th>
                    <th className="px-3 py-2.5 text-center font-medium">Status</th>
                    <th className="font-numeric px-3 py-2.5 text-right font-medium">
                      Wynik netto
                    </th>
                    <th className="px-3 py-2.5 font-medium">Notatka</th>
                    <th className="font-numeric pl-3 py-2.5 text-right font-medium">
                      Postawiono
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-muted/15">
                  {visibleBets.map((bet) => (
                    <tr key={bet.id} className="hover:bg-canvas-deep/40">
                      <td className="py-3 pr-4">
                        <MatchLabelLink matchId={bet.matchId} />
                      </td>
                      <td className="px-3 py-3">
                        <span className="font-numeric rounded-lg border border-muted/30 bg-canvas-deep px-2 py-1 text-xs font-bold text-accent">
                          {formatSelectionShort(bet.betSelection)} ({bet.betSelection})
                        </span>
                      </td>
                      <td className="font-numeric px-3 py-3 text-right font-semibold text-accent">
                        {formatOdds(bet.oddsTaken)}
                      </td>
                      <td className="font-numeric px-3 py-3 text-right text-text-secondary">
                        {formatCurrency(bet.stake)}
                      </td>
                      <td className="px-3 py-3 text-center">
                        <BetStatusBadge status={bet.status} />
                      </td>
                      <td
                        className={`font-numeric px-3 py-3 text-right font-semibold ${
                          bet.profitLoss > 0
                            ? 'text-positive'
                            : bet.profitLoss < 0
                              ? 'text-negative'
                              : 'text-text-secondary'
                        }`}
                      >
                        {formatSignedCurrency(bet.profitLoss)}
                      </td>
                      <td className="max-w-[200px] truncate px-3 py-3 text-xs text-text-secondary">
                        {bet.note || '—'}
                      </td>
                      <td className="font-numeric pl-3 py-3 text-right text-xs text-text-secondary">
                        {formatDateTime(bet.placedAt)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <PaginationControls
              offset={offset}
              limit={PAGE_SIZE}
              hasNextPage={hasNextPage}
              onChangeOffset={setOffset}
            />
          </>
        )}
      </Card>
    </div>
  );
}
