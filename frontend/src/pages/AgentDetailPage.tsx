import { useMemo } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Bot, MessageSquareQuote } from 'lucide-react';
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
} from '../components/ui/Primitives';
import { useAuth } from '../context/AuthContext';
import { formatSelectionShort } from '../domain/odds';
import {
  useAgentBets,
  useAgents,
  useAgentsLeaderboard,
} from '../hooks/useBackendQueries';
import { formatDateOnly, formatDateTime } from '../utils/date';
import {
  formatCurrency,
  formatExpectedValue,
  formatOdds,
  formatRoi,
  formatSignedCurrency,
  roundToCents,
} from '../utils/decimal';

export function AgentDetailPage() {
  const { id } = useParams();
  const { isAdmin } = useAuth();
  const agentId = id ? Number.parseInt(id, 10) : null;

  const { data: agents } = useAgents();
  const { data: leaderboard } = useAgentsLeaderboard();
  const { data: bets, isLoading } = useAgentBets(agentId);

  const agent = useMemo(
    () => (agents ?? []).find((item) => item.id === agentId) ?? null,
    [agents, agentId]
  );
  const leaderboardEntry = useMemo(
    () => (leaderboard ?? []).find((item) => item.id === agentId) ?? null,
    [leaderboard, agentId]
  );

  const equityData = useMemo<EquityChartPoint[]>(() => {
    if (!agent || !bets) {
      return [];
    }
    const settled = [...bets]
      .filter((b) => b.status !== 'PENDING')
      .sort(
        (a, b) =>
          new Date(a.settledAt ?? a.placedAt).getTime() -
          new Date(b.settledAt ?? b.placedAt).getTime()
      );
    if (settled.length === 0) {
      return [];
    }

    let running = agent.initialBankroll;
    const points: EquityChartPoint[] = [
      { label: 'Start', bankroll: roundToCents(running) },
    ];
    for (const bet of settled) {
      running = roundToCents(running + bet.profitLoss);
      points.push({
        label: formatDateOnly(bet.settledAt ?? bet.placedAt),
        bankroll: running,
      });
    }
    return points;
  }, [agent, bets]);

  if (!agentId || Number.isNaN(agentId)) {
    return (
      <EmptyState
        title="Niepoprawny identyfikator agenta"
        action={
          <Link to={isAdmin ? '/admin?tab=agents' : '/leaderboards'}>
            <Button variant="secondary">
              {isAdmin ? 'Wróć do Panelu Admina' : 'Wróć do Rankingów'}
            </Button>
          </Link>
        }
      />
    );
  }

  return (
    <div className="space-y-6">
      <Link
        to={isAdmin ? '/admin?tab=agents' : '/leaderboards'}
        className="inline-flex items-center gap-2 text-sm text-text-secondary transition hover:text-accent"
      >
        <ArrowLeft className="h-4 w-4" />
        {isAdmin ? 'Powrót do Panelu Admina' : 'Powrót do Rankingów'}
      </Link>

      {/* Nagłówek agenta */}
      <Card className="p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-brand-gold/45 bg-brand-grape/70 text-brand-gold">
              <Bot className="h-6 w-6" />
            </div>
            <div>
              <span className="font-numeric text-xs text-muted">
                Agent #{agentId}
              </span>
              <h1 className="font-display text-2xl font-bold text-accent">
                {agent?.name ?? `Agent #${agentId}`}
              </h1>
              {agent?.strategyDescription && (
                <p className="mt-1 max-w-2xl text-sm text-text-secondary">
                  {agent.strategyDescription}
                </p>
              )}
            </div>
          </div>

          {leaderboardEntry && (
            <div className="flex flex-wrap gap-3">
              <div className="rounded-xl bg-canvas-deep px-4 py-2.5 text-right">
                <span className="block text-[10px] text-muted uppercase">
                  Saldo bieżące
                </span>
                <span className="font-numeric text-lg font-bold text-accent">
                  {formatCurrency(leaderboardEntry.currentBankroll)}
                </span>
              </div>
              <div className="rounded-xl bg-canvas-deep px-4 py-2.5 text-right">
                <span className="block text-[10px] text-muted uppercase">
                  Zysk / ROI
                </span>
                <span
                  className={`font-numeric text-lg font-bold ${
                    leaderboardEntry.totalProfit > 0
                      ? 'text-positive'
                      : leaderboardEntry.totalProfit < 0
                        ? 'text-negative'
                        : 'text-text-secondary'
                  }`}
                >
                  {formatSignedCurrency(leaderboardEntry.totalProfit)} (
                  {formatRoi(leaderboardEntry.roiPct)})
                </span>
              </div>
              <div className="rounded-xl bg-canvas-deep px-4 py-2.5 text-right">
                <span className="block text-[10px] text-muted uppercase">
                  Wygrane / Kupony
                </span>
                <span className="font-numeric text-lg font-bold text-accent">
                  {leaderboardEntry.wonBets} / {leaderboardEntry.totalBets}
                </span>
              </div>
            </div>
          )}
        </div>
      </Card>

      {/* Krzywa kapitału */}
      <Card className="p-5">
        <h2 className="font-display mb-3 text-sm font-semibold text-muted uppercase">
          Krzywa kapitału produkcyjnego
        </h2>
        <EquityCurveChart
          data={equityData}
          series={[
            {
              dataKey: 'bankroll',
              label: agent?.name ?? `Agent #${agentId}`,
              color: CHART_SERIES_COLORS[0],
            },
          ]}
          height={230}
        />
      </Card>

      {/* Historia kuponów i reasoning */}
      <Card className="p-5">
        <h2 className="font-display mb-4 text-base font-semibold text-accent">
          Historia kuponów i uzasadnienia decyzji (`reasoning`)
        </h2>

        {isLoading ? (
          <LoadingState label="Pobieranie historii zakładów agenta..." />
        ) : !bets || bets.length === 0 ? (
          <EmptyState
            title="Brak zakładów produkcyjnych"
            description="Ten agent nie postawił jeszcze żadnego zakładu w tabeli produkcyjnej `bets`."
          />
        ) : (
          <div className="space-y-3">
            {bets.map((bet) => (
              <div
                key={bet.id}
                className="rounded-xl border border-muted/25 bg-canvas-deep/75 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <MatchLabelLink matchId={bet.matchId} />
                  <div className="flex flex-wrap items-center gap-2.5 text-xs">
                    <span className="font-numeric rounded-lg bg-surface px-2.5 py-1 font-bold text-accent">
                      {formatSelectionShort(bet.betSelection)} @{' '}
                      {formatOdds(bet.oddsTaken)}
                    </span>
                    <span className="font-numeric text-text-secondary">
                      Stawka: {formatCurrency(bet.stake)}
                    </span>
                    {bet.expectedValue !== null && (
                      <span
                        className={`font-numeric rounded-md px-2 py-0.5 font-semibold ${
                          bet.expectedValue > 0
                            ? 'bg-positive/15 text-positive'
                            : 'bg-negative/15 text-negative'
                        }`}
                      >
                        EV {formatExpectedValue(bet.expectedValue)}
                      </span>
                    )}
                    <BetStatusBadge status={bet.status} />
                    <span
                      className={`font-numeric font-bold ${
                        bet.profitLoss > 0
                          ? 'text-positive'
                          : bet.profitLoss < 0
                            ? 'text-negative'
                            : 'text-text-secondary'
                      }`}
                    >
                      {formatSignedCurrency(bet.profitLoss)}
                    </span>
                  </div>
                </div>

                {bet.reasoning && (
                  <div className="mt-3 flex items-start gap-2 rounded-xl border border-muted/20 bg-surface/70 p-3 text-xs leading-relaxed text-text-secondary">
                    <MessageSquareQuote className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
                    <p>{bet.reasoning}</p>
                  </div>
                )}

                <p className="font-numeric mt-2 text-right text-[10px] text-muted">
                  Postawiono: {formatDateTime(bet.placedAt)}
                  {bet.settledAt
                    ? ` · Rozliczono: ${formatDateTime(bet.settledAt)}`
                    : ''}
                </p>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
