import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { AlertCircle, History, Play, RefreshCw } from 'lucide-react';
import { ApiClientError } from '../../api/client';
import { CHART_SERIES_COLORS } from '../charts/chartColors';
import {
  EquityCurveChart,
  type EquityChartPoint,
  type EquitySeriesMeta,
} from '../charts/EquityCurveChart';
import { MatchLabelLink } from '../ui/MatchLabelLink';
import {
  BetStatusBadge,
  Button,
  Card,
  EmptyState,
  Input,
  LoadingState,
  Select,
} from '../ui/Primitives';
import { useToast } from '../../context/ToastContext';
import { formatSelectionShort } from '../../domain/odds';
import { MAX_BET_WINDOW_MS, validateStakeInput } from '../../domain/validators';
import {
  useBacktestBets,
  useBacktestLeaderboard,
  useBacktestRun,
  useBacktestRuns,
  useLatestBacktest,
  useStartBacktest,
} from '../../hooks/useBackendQueries';
import { formatDateOnly, formatDateTime } from '../../utils/date';
import {
  formatCurrency,
  formatExpectedValue,
  formatOdds,
  formatRoi,
  formatSignedCurrency,
} from '../../utils/decimal';

export function BacktestPanel() {
  const { showToast } = useToast();

  // Parametry uruchomienia symulacji
  const [season, setSeason] = useState('2025-2026');
  const [sport, setSport] = useState('');
  const [betWindowMs, setBetWindowMs] = useState('500');
  const [initialBankroll, setInitialBankroll] = useState('');
  const [launchError, setLaunchError] = useState<string | null>(null);

  // Wybrany run_id i filtr agenta dla kuponów
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [betsAgentFilter, setBetsAgentFilter] = useState<string>('');

  const { data: runs, refetch: refetchRuns } = useBacktestRuns();
  const { data: latestReport } = useLatestBacktest(selectedRunId === null);
  const activeRunId = selectedRunId ?? latestReport?.runId ?? runs?.[0]?.runId ?? null;

  const {
    data: report,
    isLoading: isReportLoading,
    refetch: refetchReport,
  } = useBacktestRun(activeRunId);

  const isRunning = report?.status === 'RUNNING';
  const { data: leaderboardData } = useBacktestLeaderboard(activeRunId, isRunning);
  const parsedAgentFilter = betsAgentFilter
    ? Number.parseInt(betsAgentFilter, 10)
    : undefined;
  const { data: betsData } = useBacktestBets(
    activeRunId,
    parsedAgentFilter,
    isRunning
  );

  const startBacktestMutation = useStartBacktest();

  useEffect(() => {
    if (selectedRunId === null && runs && runs.length > 0) {
      setSelectedRunId(runs[0].runId);
    }
  }, [runs, selectedRunId]);

  const handleLaunch = async (e: FormEvent) => {
    e.preventDefault();
    setLaunchError(null);

    if (!season.trim()) {
      setLaunchError('Podaj etykietę sezonu (np. 2024-2025 lub 2026).');
      return;
    }
    const parsedWindow = Number.parseInt(betWindowMs, 10);
    if (
      !Number.isFinite(parsedWindow) ||
      parsedWindow < 10 ||
      parsedWindow > MAX_BET_WINDOW_MS
    ) {
      setLaunchError(`Okno zakładów musi mieścić się w 10..${MAX_BET_WINDOW_MS} ms.`);
      return;
    }

    let parsedBankroll: number | undefined;
    if (initialBankroll.trim()) {
      const validation = validateStakeInput(initialBankroll);
      if (!validation.isValid) {
        setLaunchError(validation.error);
        return;
      }
      parsedBankroll = validation.parsedValue;
    }

    try {
      const plan = await startBacktestMutation.mutateAsync({
        season: season.trim(),
        sport: sport || undefined,
        betWindowMs: parsedWindow,
        initialBankroll: parsedBankroll,
      });
      setSelectedRunId(plan.runId);
      setBetsAgentFilter('');
      showToast(
        'success',
        `Backtest #${plan.runId} uruchomiony`,
        `Sezon ${plan.season} · ${plan.totalMatches} meczów / ${plan.totalDays} dni (~${plan.estimatedSeconds.toFixed(1)} s)`
      );
    } catch (error) {
      const msg =
        error instanceof ApiClientError
          ? error.message
          : 'Nie udało się uruchomić backtestu.';
      setLaunchError(msg);
      showToast('error', 'Błąd uruchomienia backtestu', msg);
    }
  };

  // Wieloliniowy wykres krzywej kapitału (bankroll_after po match_date dla każdego agenta)
  const { chartData, chartSeries } = useMemo<{
    chartData: EquityChartPoint[];
    chartSeries: EquitySeriesMeta[];
  }>(() => {
    const lb = leaderboardData ?? report?.leaderboard ?? [];
    const allVirtualBets = report?.bets ?? [];
    if (lb.length === 0 || allVirtualBets.length === 0) {
      return { chartData: [], chartSeries: [] };
    }

    const series: EquitySeriesMeta[] = lb.map((entry, idx) => ({
      dataKey: `agent_${entry.agentId}`,
      label: entry.agentName,
      color: CHART_SERIES_COLORS[idx % CHART_SERIES_COLORS.length],
    }));

    // Punkt startowy ze startowym kapitałem każdego agenta
    const currentByAgent = new Map<number, number>();
    const startPoint: EquityChartPoint = { label: 'Start' };
    for (const entry of lb) {
      currentByAgent.set(entry.agentId, entry.initialBankroll);
      startPoint[`agent_${entry.agentId}`] = entry.initialBankroll;
    }

    // Grupowanie kuponów po dacie meczu (chronologicznie)
    const sortedBets = [...allVirtualBets]
      .filter((b) => b.bankrollAfter !== null)
      .sort(
        (a, b) =>
          new Date(a.matchDate).getTime() - new Date(b.matchDate).getTime() ||
          a.id - b.id
      );

    const points: EquityChartPoint[] = [startPoint];
    const dayOrder: string[] = [];
    const byDay = new Map<string, Map<number, number>>();

    for (const bet of sortedBets) {
      const dayKey = formatDateOnly(bet.matchDate);
      if (!byDay.has(dayKey)) {
        dayOrder.push(dayKey);
        byDay.set(dayKey, new Map());
      }
      if (bet.bankrollAfter !== null) {
        byDay.get(dayKey)?.set(bet.agentId, bet.bankrollAfter);
      }
    }

    for (const dayKey of dayOrder) {
      const updates = byDay.get(dayKey);
      updates?.forEach((val, agentId) => currentByAgent.set(agentId, val));
      const point: EquityChartPoint = { label: dayKey };
      for (const entry of lb) {
        point[`agent_${entry.agentId}`] = currentByAgent.get(entry.agentId);
      }
      points.push(point);
    }

    return { chartData: points, chartSeries: series };
  }, [leaderboardData, report]);

  const effectiveLeaderboard = leaderboardData ?? report?.leaderboard ?? [];
  const effectiveBets = betsData ?? report?.bets ?? [];
  const progressPct =
    report && report.totalDays > 0
      ? Math.min(100, Math.round((report.completedDays / report.totalDays) * 100))
      : 0;

  return (
    <div className="space-y-6">
      {/* Formularz startowy */}
      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-display text-base font-semibold text-accent">
              Uruchom symulację historyczną („Wehikuł czasu”)
            </h2>
            <p className="text-xs text-text-secondary">
              Odtwarza zakończone mecze z kursami `MARKET_AVG` dzień po dniu na w pełni izolowanych wirtualnych portfelach w pamięci (`BacktestStore`).
            </p>
          </div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              void refetchRuns();
              void refetchReport();
            }}
          >
            <RefreshCw className="h-4 w-4" />
            Odśwież
          </Button>
        </div>

        {launchError && (
          <div className="mb-4 flex items-start gap-2 rounded-xl border border-negative/45 bg-negative/10 p-3 text-xs text-negative">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{launchError}</span>
          </div>
        )}

        <form
          onSubmit={(e) => void handleLaunch(e)}
          className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5"
        >
          <div>
            <label className="mb-1 block text-xs text-muted">Sezon *</label>
            <Input
              value={season}
              onChange={(e) => setSeason(e.target.value)}
              placeholder="np. 2024-2025"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-muted">
              Dyscyplina (opcjonalnie)
            </label>
            <Select value={sport} onChange={(e) => setSport(e.target.value)}>
              <option value="">Wszystkie sporty</option>
              <option value="FOOTBALL">FOOTBALL</option>
              <option value="BASKETBALL">BASKETBALL</option>
              <option value="TENNIS">TENNIS</option>
              <option value="CS2">CS2</option>
              <option value="HOCKEY">HOCKEY</option>
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-muted">
              Okno zakładów (ms)
            </label>
            <Input
              type="number"
              min={10}
              max={MAX_BET_WINDOW_MS}
              value={betWindowMs}
              onChange={(e) => setBetWindowMs(e.target.value)}
              className="font-numeric"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-muted">
              Wspólny kapitał (opcjonalnie)
            </label>
            <Input
              value={initialBankroll}
              onChange={(e) => setInitialBankroll(e.target.value)}
              placeholder="Domyślny agenta"
              className="font-numeric"
            />
          </div>
          <div className="flex items-end">
            <Button
              type="submit"
              variant="primary"
              className="w-full"
              isLoading={startBacktestMutation.isPending}
            >
              <Play className="h-4 w-4" />
              Start backtestu
            </Button>
          </div>
        </form>
      </Card>

      {/* Historia przebiegów + raport wybranego przebiegu */}
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Lista przebiegów (MAX_STORED_RUNS = 20) */}
        <Card className="p-4 lg:col-span-3">
          <div className="mb-3 flex items-center gap-2 border-b border-muted/20 pb-2.5">
            <History className="h-4 w-4 text-accent" />
            <h3 className="font-display text-sm font-semibold text-accent">
              Historia przebiegów ({runs?.length ?? 0})
            </h3>
          </div>

          {!runs || runs.length === 0 ? (
            <p className="py-6 text-center text-xs text-text-secondary">
              Brak uruchomień w pamięci serwera.
            </p>
          ) : (
            <div className="space-y-2">
              {runs.map((run) => {
                const isSelected = activeRunId === run.runId;
                return (
                  <button
                    key={run.runId}
                    type="button"
                    onClick={() => {
                      setSelectedRunId(run.runId);
                      setBetsAgentFilter('');
                    }}
                    className={`w-full cursor-pointer rounded-xl border p-3 text-left transition ${
                      isSelected
                        ? 'border-accent bg-canvas-deep'
                        : 'border-muted/25 bg-canvas-deep/45 hover:border-muted/50'
                    }`}
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-numeric font-bold text-accent">
                        Run #{run.runId}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          run.status === 'RUNNING'
                            ? 'bg-warning/20 text-warning'
                            : run.status === 'COMPLETED'
                              ? 'bg-positive/20 text-positive'
                              : 'bg-negative/20 text-negative'
                        }`}
                      >
                        {run.status}
                      </span>
                    </div>
                    <p className="mt-1 text-xs font-medium text-accent">
                      {run.season} {run.sport ? `· ${run.sport}` : '· Wszystkie'}
                    </p>
                    <p className="font-numeric mt-0.5 text-[11px] text-text-secondary">
                      Dni: {run.completedDays}/{run.totalDays} · Kupony: {run.totalBets}
                    </p>
                  </button>
                );
              })}
            </div>
          )}
        </Card>

        {/* Główny raport wybranego przebiegu */}
        <div className="space-y-5 lg:col-span-9">
          {isReportLoading ? (
            <LoadingState label="Ładowanie raportu symulacji..." />
          ) : !report ? (
            <EmptyState
              title="Nie uruchomiono jeszcze żadnego backtestu"
              description="Upewnij się, że masz zakończone mecze z wystawionymi kursami MARKET_AVG oraz podłączonych agentów WebSocket, a następnie uruchom symulację powyżej."
            />
          ) : (
            <>
              {/* Pasek postępu i metadane */}
              <Card className="p-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="font-display text-lg font-bold text-accent">
                      Przebieg #{report.runId} — Sezon {report.season}
                      {report.sport ? ` (${report.sport})` : ''}
                    </h3>
                    <p className="font-numeric mt-0.5 text-xs text-text-secondary">
                      Start: {formatDateTime(report.startedAt)}
                      {report.finishedAt
                        ? ` · Koniec: ${formatDateTime(report.finishedAt)}`
                        : ' · Symulacja w toku...'}
                    </p>
                  </div>
                  <div className="font-numeric flex gap-4 text-xs">
                    <div>
                      <span className="block text-muted">Mecze</span>
                      <strong className="text-accent">{report.totalMatches}</strong>
                    </div>
                    <div>
                      <span className="block text-muted">Postęp dni</span>
                      <strong className="text-accent">
                        {report.completedDays}/{report.totalDays} ({progressPct}%)
                      </strong>
                    </div>
                    <div>
                      <span className="block text-muted">Okno</span>
                      <strong className="text-accent">{report.betWindowMs} ms</strong>
                    </div>
                  </div>
                </div>

                <div className="mt-3 h-2 overflow-hidden rounded-full bg-canvas-deep">
                  <div
                    className={`h-full transition-all duration-300 ${
                      report.status === 'FAILED'
                        ? 'bg-brand-terracotta'
                        : report.status === 'COMPLETED'
                          ? 'bg-positive'
                          : 'bg-brand-gold'
                    }`}
                    style={{ width: `${progressPct}%` }}
                  />
                </div>

                {report.error && (
                  <p className="mt-2.5 rounded-lg bg-negative/15 p-2.5 text-xs text-negative">
                    Błąd przebiegu: {report.error}
                  </p>
                )}
              </Card>

              {/* Wieloliniowa krzywa kapitału */}
              <Card className="p-5">
                <h3 className="font-display mb-3 text-sm font-semibold text-muted uppercase">
                  Krzywa wirtualnych portfeli w czasie (`bankroll_after`)
                </h3>
                <EquityCurveChart
                  data={chartData}
                  series={chartSeries}
                  height={280}
                />
              </Card>

              {/* Wirtualny leaderboard */}
              <Card className="p-5">
                <h3 className="font-display mb-3 text-sm font-semibold text-muted uppercase">
                  Wirtualny ranking agentów ({effectiveLeaderboard.length})
                </h3>
                {effectiveLeaderboard.length === 0 ? (
                  <p className="text-xs text-text-secondary">
                    Brak aktywnych agentów w tym przebiegu.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-muted/25 text-muted">
                          <th className="py-2 pr-3 font-medium">#</th>
                          <th className="px-2 py-2 font-medium">Agent</th>
                          <th className="font-numeric px-2 py-2 text-right font-medium">
                            Start
                          </th>
                          <th className="font-numeric px-2 py-2 text-right font-medium">
                            Saldo końcowe
                          </th>
                          <th className="font-numeric px-2 py-2 text-right font-medium">
                            Zysk netto
                          </th>
                          <th className="font-numeric px-2 py-2 text-right font-medium">
                            ROI %
                          </th>
                          <th className="font-numeric pl-2 py-2 text-right font-medium">
                            W / L / V (Łącznie)
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-muted/15">
                        {effectiveLeaderboard.map((row, idx) => (
                          <tr key={row.agentId} className="hover:bg-canvas-deep/40">
                            <td className="font-numeric py-2.5 pr-3 font-bold text-muted">
                              {idx + 1}
                            </td>
                            <td className="px-2 py-2.5">
                              <span className="font-semibold text-accent">
                                {row.agentName}
                              </span>
                            </td>
                            <td className="font-numeric px-2 py-2.5 text-right text-text-secondary">
                              {formatCurrency(row.initialBankroll)}
                            </td>
                            <td className="font-numeric px-2 py-2.5 text-right font-bold text-accent">
                              {formatCurrency(row.currentBankroll)}
                            </td>
                            <td
                              className={`font-numeric px-2 py-2.5 text-right font-semibold ${
                                row.totalProfit > 0
                                  ? 'text-positive'
                                  : row.totalProfit < 0
                                    ? 'text-negative'
                                    : 'text-text-secondary'
                              }`}
                            >
                              {formatSignedCurrency(row.totalProfit)}
                            </td>
                            <td
                              className={`font-numeric px-2 py-2.5 text-right font-semibold ${
                                row.roiPct > 0
                                  ? 'text-positive'
                                  : row.roiPct < 0
                                    ? 'text-negative'
                                    : 'text-text-secondary'
                              }`}
                            >
                              {formatRoi(row.roiPct)}
                            </td>
                            <td className="font-numeric pl-2 py-2.5 text-right text-text-secondary">
                              <span className="text-positive">{row.wonBets}</span> /{' '}
                              <span className="text-negative">{row.lostBets}</span> /{' '}
                              <span>{row.voidBets}</span> ({row.totalBets})
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>

              {/* Wirtualne kupony z filtrem agent_id */}
              <Card className="p-5">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
                  <h3 className="font-display text-sm font-semibold text-muted uppercase">
                    Wirtualne kupony ({effectiveBets.length})
                  </h3>
                  <div className="w-56">
                    <Select
                      value={betsAgentFilter}
                      onChange={(e) => setBetsAgentFilter(e.target.value)}
                      className="py-1.5 text-xs"
                    >
                      <option value="">Wszyscy agenci</option>
                      {effectiveLeaderboard.map((entry) => (
                        <option key={entry.agentId} value={entry.agentId}>
                          #{entry.agentId} · {entry.agentName}
                        </option>
                      ))}
                    </Select>
                  </div>
                </div>

                {effectiveBets.length === 0 ? (
                  <p className="py-6 text-center text-xs text-text-secondary">
                    Żaden agent nie postawił kuponu w tym przebiegu (podłącz agenta do `/ws/agent` przed startem backtestu).
                  </p>
                ) : (
                  <div className="max-h-[420px] overflow-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-muted/25 text-muted">
                          <th className="py-2 pr-2 font-medium">Data meczu</th>
                          <th className="px-2 py-2 font-medium">Agent</th>
                          <th className="px-2 py-2 font-medium">Mecz</th>
                          <th className="px-2 py-2 font-medium">Typ / Kurs</th>
                          <th className="font-numeric px-2 py-2 text-right font-medium">
                            Stawka
                          </th>
                          <th className="font-numeric px-2 py-2 text-right font-medium">
                            EV
                          </th>
                          <th className="px-2 py-2 text-center font-medium">
                            Status
                          </th>
                          <th className="font-numeric px-2 py-2 text-right font-medium">
                            P&amp;L
                          </th>
                          <th className="font-numeric pl-2 py-2 text-right font-medium">
                            Saldo po
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-muted/15">
                        {effectiveBets.map((bet) => (
                          <tr key={bet.id} className="hover:bg-canvas-deep/40">
                            <td className="font-numeric py-2 pr-2 text-text-secondary">
                              {formatDateOnly(bet.matchDate)}
                            </td>
                            <td className="font-numeric px-2 py-2 text-accent">
                              #{bet.agentId}
                            </td>
                            <td className="px-2 py-2">
                              <MatchLabelLink matchId={bet.matchId} />
                            </td>
                            <td className="font-numeric px-2 py-2 font-semibold text-accent">
                              {formatSelectionShort(bet.betSelection)} @{' '}
                              {formatOdds(bet.oddsTaken)}
                            </td>
                            <td className="font-numeric px-2 py-2 text-right text-text-secondary">
                              {formatCurrency(bet.stake, false)}
                            </td>
                            <td className="font-numeric px-2 py-2 text-right text-text-secondary">
                              {formatExpectedValue(bet.expectedValue)}
                            </td>
                            <td className="px-2 py-2 text-center">
                              <BetStatusBadge status={bet.status} />
                            </td>
                            <td
                              className={`font-numeric px-2 py-2 text-right font-semibold ${
                                bet.profitLoss > 0
                                  ? 'text-positive'
                                  : bet.profitLoss < 0
                                    ? 'text-negative'
                                    : 'text-text-secondary'
                              }`}
                            >
                              {formatSignedCurrency(bet.profitLoss, false)}
                            </td>
                            <td className="font-numeric pl-2 py-2 text-right font-semibold text-accent">
                              {bet.bankrollAfter !== null
                                ? formatCurrency(bet.bankrollAfter, false)
                                : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
