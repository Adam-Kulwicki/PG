import { useEffect, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Activity,
  AlertCircle,
  Bot,
  CheckCircle2,
  Database,
  ExternalLink,
  Gavel,
  History,
  Send,
  Shield,
  Sparkles,
} from 'lucide-react';
import { ApiClientError } from '../api/client';
import type { IngestSportTarget } from '../api/services';
import { AdminAgentsPanel } from '../components/agents/AdminAgentsPanel';
import { BacktestPanel } from '../components/lab/BacktestPanel';
import { MatchLabelLink } from '../components/ui/MatchLabelLink';
import {
  BetStatusBadge,
  Button,
  Card,
  EmptyState,
  Input,
  LoadingState,
  Select,
} from '../components/ui/Primitives';
import { useToast } from '../context/ToastContext';
import {
  DEFAULT_BOOKMAKER_MARGIN,
  formatSelectionShort,
  previewMarketOdds,
} from '../domain/odds';
import type { BetStatus } from '../domain/types';
import { validateProbabilities } from '../domain/validators';
import {
  useAdminUserBets,
  useCreatePrediction,
  useHealth,
  useMatchDetail,
  useMatches,
  useSettleSimulation,
  useTriggerIngest,
  useUsersLeaderboard,
} from '../hooks/useBackendQueries';
import { formatDateTime } from '../utils/date';
import {
  formatCurrency,
  formatOdds,
  formatSignedCurrency,
} from '../utils/decimal';

type AdminTab = 'agents' | 'backtest' | 'predictions' | 'ops' | 'system';

const VALID_TABS: AdminTab[] = [
  'agents',
  'backtest',
  'predictions',
  'ops',
  'system',
];

const INGEST_TARGETS: {
  key: IngestSportTarget;
  title: string;
  description: string;
}[] = [
  {
    key: 'football',
    title: 'Piłka nożna',
    description:
      'football-data.co.uk (Top 5 lig), Football-Data.org v4, ClubElo (D - 1).',
  },
  {
    key: 'basketball',
    title: 'Koszykówka (NBA)',
    description:
      'stats.nba.com (teamgamelogs + zawodnicy), cdn.nba.com oraz kontuzje ESPN.',
  },
  {
    key: 'tennis',
    title: 'Tenis (ATP / WTA)',
    description:
      'Archiwum Sackmanna (przy history=true) + bieżący ESPN Scoreboard.',
  },
  {
    key: 'cs2',
    title: 'Counter-Strike 2',
    description:
      'PandaScore Free (/csgo/* + składy) oraz wzbogacanie z Kaggle CSV.',
  },
  {
    key: 'hockey',
    title: 'Hokej na lodzie (NHL)',
    description:
      'Publiczne API NHL (api-web.nhle.com/v1): Regular Season, Playoffs oraz REG/OT/SO.',
  },
];

/**
 * Skonsolidowany Panel Administratora (`/admin`) obejmujący tworzenie agentów AI,
 * konsolę WebSocket, symulacje Backtestera, wstawianie kursów, rozliczenia, ETL oraz inspektora kont.
 */
export function AdminPanelPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const rawTab = searchParams.get('tab') as AdminTab | null;
  const activeTab: AdminTab =
    rawTab && VALID_TABS.includes(rawTab) ? rawTab : 'agents';

  const setActiveTab = (tab: AdminTab) => {
    setSearchParams({ tab });
  };

  const { showToast } = useToast();

  // --- Sekcja Rozliczenia i Ingest ---
  const [includeHistory, setIncludeHistory] = useState(false);
  const settleMutation = useSettleSimulation();
  const ingestMutation = useTriggerIngest();
  const [lastSettle, setLastSettle] = useState<{
    settledBets: number;
    settledAgentBets: number;
    settledUserBets: number;
  } | null>(null);

  const handleSettle = async () => {
    try {
      const res = await settleMutation.mutateAsync();
      setLastSettle(res);
      showToast(
        'success',
        'Rozliczenie zakończone',
        `Rozliczono ${res.settledBets} kuponów (agenci: ${res.settledAgentBets}, typerzy: ${res.settledUserBets}).`
      );
    } catch (error) {
      showToast(
        'error',
        'Błąd rozliczenia',
        error instanceof ApiClientError
          ? error.message
          : 'Nie udało się rozliczyć kuponów.'
      );
    }
  };

  const handleIngest = async (target: IngestSportTarget) => {
    try {
      const res = await ingestMutation.mutateAsync({
        sport: target,
        includeHistory,
      });
      showToast(
        'success',
        'Import danych uruchomiony w tle (202 Accepted)',
        `Zakolejkowano: ${res.started.join(', ')} (history=${String(res.history)})`
      );
    } catch (error) {
      showToast(
        'error',
        'Błąd uruchamiania ETL',
        error instanceof ApiClientError
          ? error.message
          : 'Nie udało się uruchomić importu.'
      );
    }
  };

  // --- Sekcja Wstawianie kursów (`POST /api/v1/predictions`) ---
  const [predMatchId, setPredMatchId] = useState('');
  const [modelName, setModelName] = useState('Admin_Manual_Odds');
  const [modelVersion, setModelVersion] = useState('1.0');
  const [probHome, setProbHome] = useState('0.45');
  const [probDraw, setProbDraw] = useState('0.25');
  const [probAway, setProbAway] = useState('0.30');
  const [extraMetricsJson, setExtraMetricsJson] = useState('{}');
  const [predError, setPredError] = useState<string | null>(null);

  const parsedPredMatchId = predMatchId ? Number.parseInt(predMatchId, 10) : null;
  const { data: selectedPredMatch } = useMatchDetail(parsedPredMatchId);
  const { data: upcomingSampleMatches } = useMatches({
    status: 'SCHEDULED',
    limit: 100,
  });
  const createPredictionMutation = useCreatePrediction();

  const isSelectedFootball =
    !selectedPredMatch || selectedPredMatch.sport.toUpperCase() === 'FOOTBALL';

  useEffect(() => {
    if (
      selectedPredMatch &&
      selectedPredMatch.sport.toUpperCase() !== 'FOOTBALL'
    ) {
      setProbDraw('0.00');
    }
  }, [selectedPredMatch]);

  const pHomeNum = Number.parseFloat(probHome) || 0;
  const pDrawNum = isSelectedFootball ? Number.parseFloat(probDraw) || 0 : 0;
  const pAwayNum = Number.parseFloat(probAway) || 0;
  const oddsPreview = previewMarketOdds(
    pHomeNum,
    pDrawNum,
    pAwayNum,
    isSelectedFootball,
    DEFAULT_BOOKMAKER_MARGIN
  );

  const handleCreatePrediction = async (e: FormEvent) => {
    e.preventDefault();
    setPredError(null);

    if (!parsedPredMatchId || parsedPredMatchId <= 0) {
      setPredError('Wybierz mecz lub wpisz poprawny match_id.');
      return;
    }
    if (!modelName.trim()) {
      setPredError('Podaj nazwę modelu (model_name).');
      return;
    }
    const probErr = validateProbabilities(pHomeNum, pDrawNum, pAwayNum);
    if (probErr) {
      setPredError(probErr);
      return;
    }

    let parsedExtra: Record<string, unknown> = {};
    if (extraMetricsJson.trim()) {
      try {
        const candidate = JSON.parse(extraMetricsJson);
        if (
          typeof candidate !== 'object' ||
          candidate === null ||
          Array.isArray(candidate)
        ) {
          setPredError(
            'extra_metrics musi być poprawnym obiektem JSON (np. {}).'
          );
          return;
        }
        parsedExtra = candidate as Record<string, unknown>;
      } catch {
        setPredError('Niepoprawna składnia JSON w polu extra_metrics.');
        return;
      }
    }

    try {
      await createPredictionMutation.mutateAsync({
        matchId: parsedPredMatchId,
        modelName: modelName.trim(),
        modelVersion: modelVersion.trim() || '1.0',
        probHome: pHomeNum,
        probDraw: isSelectedFootball ? pDrawNum : 0,
        probAway: pAwayNum,
        extraMetrics: parsedExtra,
      });
      showToast(
        'success',
        'Kurs MARKET_AVG wystawiony!',
        `Zapisano wycenę dla meczu #${parsedPredMatchId} i rozgłoszono okazję agentom WS.`
      );
    } catch (error) {
      setPredError(
        error instanceof ApiClientError
          ? error.message
          : 'Nie udało się zapisać predykcji i kursu.'
      );
    }
  };

  // --- Sekcja System & Inspektor użytkowników ---
  const { data: health, refetch: refetchHealth } = useHealth(true);
  const { data: usersList } = useUsersLeaderboard();
  const prefillUserId = searchParams.get('userId') ?? '';
  const [inspectUserId, setInspectUserId] = useState(prefillUserId);
  const [inspectStatus, setInspectStatus] = useState<BetStatus | ''>('');

  useEffect(() => {
    if (prefillUserId) {
      setInspectUserId(prefillUserId);
    }
  }, [prefillUserId]);

  const parsedInspectUserId = inspectUserId
    ? Number.parseInt(inspectUserId, 10)
    : null;
  const {
    data: inspectedBets,
    isLoading: isInspectLoading,
    error: inspectError,
  } = useAdminUserBets(parsedInspectUserId, {
    status: inspectStatus,
    limit: 100,
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="mb-1 inline-flex items-center gap-1.5 rounded-full border border-brand-gold/50 bg-brand-gold/12 px-2.5 py-0.5 text-[11px] font-semibold text-brand-gold">
            <Shield className="h-3.5 w-3.5" />
            Strefa Administratora
          </div>
          <h1 className="font-display text-2xl font-bold text-accent sm:text-3xl">
            Panel Admina
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Zarządzanie agentami AI, symulacje historyczne, wstawianie kursów, rozliczanie kuponów, ETL oraz diagnostyka systemu.
          </p>
        </div>

        <div className="panel-border flex flex-wrap rounded-xl bg-surface p-1">
          {(
            [
              ['agents', 'Agenci AI', Bot],
              ['backtest', 'Symulacje', History],
              ['predictions', 'Wstawianie kursów', Sparkles],
              ['ops', 'Rozliczenia & ETL', Database],
              ['system', 'Użytkownicy & System', Shield],
            ] as [AdminTab, string, typeof Bot][]
          ).map(([key, label, Icon]) => (
            <button
              key={key}
              type="button"
              onClick={() => setActiveTab(key)}
              className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition ${
                activeTab === key
                  ? 'brand-cta font-bold'
                  : 'text-text-secondary hover:text-accent'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>
      </div>

      {activeTab === 'agents' && <AdminAgentsPanel />}

      {activeTab === 'backtest' && <BacktestPanel />}

      {activeTab === 'predictions' && (
        <div className="grid gap-6 lg:grid-cols-12">
          <Card className="p-6 lg:col-span-7">
            <h2 className="font-display text-lg font-bold text-accent">
              Wstawianie kursów (`POST /api/v1/predictions`)
            </h2>
            <p className="mt-1 text-xs text-text-secondary">
              Przesyła prawdopodobieństwa bazowe, na podstawie których backend wylicza i zapisuje kursy bukmacherskie `MARKET_AVG` (dla meczów nadchodzących i historycznych).
            </p>

            {predError && (
              <div className="mt-4 flex items-start gap-2 rounded-xl border border-negative/45 bg-negative/10 p-3 text-xs text-negative">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{predError}</span>
              </div>
            )}

            <form
              onSubmit={(e) => void handleCreatePrediction(e)}
              className="mt-4 space-y-4"
            >
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    Wybierz nadchodzący mecz
                  </label>
                  <Select
                    value={predMatchId}
                    onChange={(e) => setPredMatchId(e.target.value)}
                  >
                    <option value="">Wybierz z listy nadchodzących...</option>
                    {(upcomingSampleMatches ?? []).map((m) => (
                      <option key={m.id} value={m.id}>
                        #{m.id} · {m.homeName} vs {m.awayName} ({m.competitionCode})
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    Lub wpisz `match_id` ręcznie (także FINISHED)
                  </label>
                  <Input
                    value={predMatchId}
                    onChange={(e) => setPredMatchId(e.target.value)}
                    placeholder="np. 4"
                    className="font-numeric"
                  />
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    Nazwa modelu (`model_name`)
                  </label>
                  <Input
                    value={modelName}
                    onChange={(e) => setModelName(e.target.value)}
                    placeholder="np. XGBoost_Football"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    Wersja modelu (`model_version`)
                  </label>
                  <Input
                    value={modelVersion}
                    onChange={(e) => setModelVersion(e.target.value)}
                    placeholder="1.0"
                    className="font-numeric"
                  />
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    prob_home (0–1)
                  </label>
                  <Input
                    type="number"
                    step="0.01"
                    min="0"
                    max="1"
                    value={probHome}
                    onChange={(e) => setProbHome(e.target.value)}
                    className="font-numeric"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    prob_draw {!isSelectedFootball && '(niedostępny)'}
                  </label>
                  <Input
                    type="number"
                    step="0.01"
                    min="0"
                    max="1"
                    disabled={!isSelectedFootball}
                    value={isSelectedFootball ? probDraw : '0.00'}
                    onChange={(e) => setProbDraw(e.target.value)}
                    className="font-numeric"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    prob_away (0–1)
                  </label>
                  <Input
                    type="number"
                    step="0.01"
                    min="0"
                    max="1"
                    value={probAway}
                    onChange={(e) => setProbAway(e.target.value)}
                    className="font-numeric"
                  />
                </div>
              </div>

              <p className="font-numeric text-xs text-text-secondary">
                Suma prawdopodobieństw:{' '}
                <strong
                  className={
                    Math.abs(pHomeNum + pDrawNum + pAwayNum - 1) <= 0.01
                      ? 'text-positive'
                      : 'text-negative'
                  }
                >
                  {(pHomeNum + pDrawNum + pAwayNum).toFixed(4)}
                </strong>{' '}
                (wymagane 1.00 ± 0.01)
              </p>

              <div>
                <label className="mb-1 block text-xs text-muted">
                  Dodatkowe metryki (`extra_metrics` JSON)
                </label>
                <textarea
                  rows={3}
                  value={extraMetricsJson}
                  onChange={(e) => setExtraMetricsJson(e.target.value)}
                  className="font-numeric w-full rounded-xl border border-muted/30 bg-canvas-deep px-3 py-2 text-xs text-accent focus:border-accent/70 focus:outline-none"
                />
              </div>

              <Button
                type="submit"
                variant="primary"
                size="lg"
                isLoading={createPredictionMutation.isPending}
              >
                <Send className="h-4 w-4" />
                Wystaw kursy MARKET_AVG
              </Button>
            </form>
          </Card>

          <Card className="space-y-4 p-6 lg:col-span-5">
            <h3 className="font-display text-sm font-semibold text-muted uppercase">
              Podgląd wynikowych kursów (marża 5%)
            </h3>

            {selectedPredMatch ? (
              <div className="rounded-xl bg-canvas-deep p-4 text-sm">
                <p className="font-semibold text-accent">
                  {selectedPredMatch.homeName}{' '}
                  <span className="text-muted">vs</span>{' '}
                  {selectedPredMatch.awayName}
                </p>
                <p className="mt-1 text-xs text-text-secondary">
                  {selectedPredMatch.sport} · {selectedPredMatch.competitionName} ·{' '}
                  {selectedPredMatch.status}
                </p>
              </div>
            ) : (
              <p className="text-xs text-text-secondary">
                Wybierz mecz po lewej, aby dopasować rynek (1X2 dla piłki nożnej, 12 dla pozostałych sportów).
              </p>
            )}

            <div className="grid grid-cols-3 gap-2.5 text-center">
              <div className="rounded-xl border border-muted/30 bg-canvas-deep p-3">
                <span className="block text-[11px] text-muted">Kurs 1</span>
                <span className="font-numeric mt-1 block text-xl font-bold text-accent">
                  {formatOdds(oddsPreview.oddsHome)}
                </span>
              </div>
              <div className="rounded-xl border border-muted/30 bg-canvas-deep p-3">
                <span className="block text-[11px] text-muted">Kurs X</span>
                <span className="font-numeric mt-1 block text-xl font-bold text-accent">
                  {formatOdds(oddsPreview.oddsDraw)}
                </span>
              </div>
              <div className="rounded-xl border border-muted/30 bg-canvas-deep p-3">
                <span className="block text-[11px] text-muted">Kurs 2</span>
                <span className="font-numeric mt-1 block text-xl font-bold text-accent">
                  {formatOdds(oddsPreview.oddsAway)}
                </span>
              </div>
            </div>
          </Card>
        </div>
      )}

      {activeTab === 'ops' && (
        <div className="space-y-6">
          <Card className="p-6">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="font-display flex items-center gap-2 text-lg font-bold text-accent">
                  <Gavel className="h-5 w-5" />
                  Rozliczenie kuponów produkcyjnych (`POST /api/v1/simulation/settle`)
                </h2>
                <p className="mt-1 text-xs text-text-secondary">
                  Rozlicza wszystkie oczekujące kupony (`PENDING`) agentów AI i typerów dla meczów `FINISHED` lub `CANCELLED`.
                </p>
              </div>
              <Button
                variant="primary"
                size="lg"
                isLoading={settleMutation.isPending}
                onClick={() => void handleSettle()}
              >
                Rozlicz zakończone mecze
              </Button>
            </div>

            {lastSettle && (
              <div className="mt-4 grid gap-3 rounded-xl border border-positive/35 bg-positive/10 p-4 sm:grid-cols-3">
                <div>
                  <span className="text-xs text-text-secondary">
                    Łącznie rozliczono
                  </span>
                  <p className="font-numeric text-xl font-bold text-positive">
                    {lastSettle.settledBets}
                  </p>
                </div>
                <div>
                  <span className="text-xs text-text-secondary">
                    Kupony agentów AI
                  </span>
                  <p className="font-numeric text-xl font-bold text-accent">
                    {lastSettle.settledAgentBets}
                  </p>
                </div>
                <div>
                  <span className="text-xs text-text-secondary">
                    Kupony typerów
                  </span>
                  <p className="font-numeric text-xl font-bold text-accent">
                    {lastSettle.settledUserBets}
                  </p>
                </div>
              </div>
            )}
          </Card>

          <Card className="p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-4 border-b border-muted/20 pb-4">
              <div>
                <h2 className="font-display flex items-center gap-2 text-lg font-bold text-accent">
                  <Database className="h-5 w-5" />
                  Ręczny import danych sportowych (`POST /api/v1/ingest/{'{sport}'}`)
                </h2>
                <p className="mt-1 text-xs text-text-secondary">
                  Uruchamia asynchroniczną synchronizację zewnętrznych źródeł danych w tle (`202 Accepted`).
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-muted/30 bg-canvas-deep px-3 py-2 text-xs text-accent">
                  <input
                    type="checkbox"
                    checked={includeHistory}
                    onChange={(e) => setIncludeHistory(e.target.checked)}
                    className="h-4 w-4 accent-accent"
                  />
                  Pobierz również sezony historyczne (`?history=true`)
                </label>
                <Button
                  variant="primary"
                  isLoading={ingestMutation.isPending}
                  onClick={() => void handleIngest('all')}
                >
                  Synchronizuj wszystkie (ALL)
                </Button>
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
              {INGEST_TARGETS.map((item) => (
                <div
                  key={item.key}
                  className="flex flex-col justify-between rounded-xl border border-muted/25 bg-canvas-deep p-4"
                >
                  <div>
                    <h3 className="font-display text-sm font-bold text-accent">
                      {item.title}
                    </h3>
                    <p className="mt-1.5 text-xs leading-relaxed text-text-secondary">
                      {item.description}
                    </p>
                  </div>
                  <Button
                    variant="secondary"
                    size="sm"
                    className="mt-4 w-full"
                    disabled={ingestMutation.isPending}
                    onClick={() => void handleIngest(item.key)}
                  >
                    Uruchom `{item.key}`
                  </Button>
                </div>
              ))}
            </div>
          </Card>
        </div>
      )}

      {activeTab === 'system' && (
        <div className="space-y-6">
          <Card className="p-6">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="font-display flex items-center gap-2 text-lg font-bold text-accent">
                  <Activity className="h-5 w-5" />
                  Diagnostyka serwera (`GET /health`)
                </h2>
                <p className="mt-1 text-xs text-text-secondary">
                  Stan połączenia z PostgreSQL oraz liczba aktywnych agentów podłączonych przez WebSocket.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => void refetchHealth()}
                >
                  Sprawdź teraz
                </Button>
                <a href="/docs" target="_blank" rel="noreferrer">
                  <Button variant="secondary" size="sm">
                    Swagger UI
                    <ExternalLink className="h-3.5 w-3.5" />
                  </Button>
                </a>
                <a href="/api-docs/openapi.json" target="_blank" rel="noreferrer">
                  <Button variant="ghost" size="sm">
                    OpenAPI JSON
                  </Button>
                </a>
              </div>
            </div>

            {health && (
              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <div className="rounded-xl bg-canvas-deep p-4">
                  <span className="text-xs text-muted">Status usługi</span>
                  <p className="mt-1 flex items-center gap-1.5 text-lg font-bold text-positive uppercase">
                    <CheckCircle2 className="h-5 w-5" />
                    {health.status}
                  </p>
                </div>
                <div className="rounded-xl bg-canvas-deep p-4">
                  <span className="text-xs text-muted">PostgreSQL</span>
                  <p className="mt-1 text-lg font-bold text-accent uppercase">
                    {health.database}
                  </p>
                </div>
                <div className="rounded-xl bg-canvas-deep p-4">
                  <span className="text-xs text-muted">
                    Podłączeni agenci WS
                  </span>
                  <p className="font-numeric mt-1 text-lg font-bold text-accent">
                    {health.connectedWsAgents}
                  </p>
                </div>
              </div>
            )}
          </Card>

          <Card className="p-6">
            <h2 className="font-display flex items-center gap-2 text-lg font-bold text-accent">
              <Shield className="h-5 w-5" />
              Inspektor kuponów typera (`GET /api/v1/users/{'{id}'}/bets`)
            </h2>
            <p className="mt-1 text-xs text-text-secondary">
              Podgląd historii zakładów wybranego gracza.
            </p>

            <div className="mt-4 space-y-4">
              <div className="grid gap-3 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    Wybierz użytkownika z rankingu
                  </label>
                  <Select
                    value={inspectUserId}
                    onChange={(e) => setInspectUserId(e.target.value)}
                  >
                    <option value="">Wybierz typera...</option>
                    {(usersList ?? []).map((u) => (
                      <option key={u.id} value={u.id}>
                        #{u.id} · {u.username}
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    Lub wpisz ID ręcznie
                  </label>
                  <Input
                    value={inspectUserId}
                    onChange={(e) => setInspectUserId(e.target.value)}
                    placeholder="user_id"
                    className="font-numeric"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-muted">
                    Filtr statusu
                  </label>
                  <Select
                    value={inspectStatus}
                    onChange={(e) =>
                      setInspectStatus(e.target.value as BetStatus | '')
                    }
                  >
                    <option value="">Wszystkie</option>
                    <option value="PENDING">PENDING</option>
                    <option value="WON">WON</option>
                    <option value="LOST">LOST</option>
                    <option value="VOID">VOID</option>
                  </Select>
                </div>
              </div>

              {isInspectLoading ? (
                <LoadingState label="Pobieranie kuponów użytkownika..." />
              ) : inspectError ? (
                <div className="rounded-xl border border-negative/45 bg-negative/10 p-3 text-xs text-negative">
                  {inspectError instanceof Error
                    ? inspectError.message
                    : 'Nie udało się pobrać kuponów.'}
                </div>
              ) : !parsedInspectUserId ? (
                <EmptyState title="Wybierz użytkownika do inspekcji" />
              ) : !inspectedBets || inspectedBets.length === 0 ? (
                <EmptyState title="Brak kuponów dla tego użytkownika" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-muted/25 text-muted">
                        <th className="py-2 pr-3 font-medium">Mecz</th>
                        <th className="px-2 py-2 font-medium">Typ / Kurs</th>
                        <th className="font-numeric px-2 py-2 text-right font-medium">
                          Stawka
                        </th>
                        <th className="px-2 py-2 text-center font-medium">
                          Status
                        </th>
                        <th className="font-numeric px-2 py-2 text-right font-medium">
                          Wynik netto
                        </th>
                        <th className="px-2 py-2 font-medium">Notatka</th>
                        <th className="font-numeric pl-2 py-2 text-right font-medium">
                          Data
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-muted/15">
                      {inspectedBets.map((bet) => (
                        <tr key={bet.id}>
                          <td className="py-2.5 pr-3">
                            <MatchLabelLink matchId={bet.matchId} />
                          </td>
                          <td className="font-numeric px-2 py-2.5 font-semibold text-accent">
                            {formatSelectionShort(bet.betSelection)} @{' '}
                            {formatOdds(bet.oddsTaken)}
                          </td>
                          <td className="font-numeric px-2 py-2.5 text-right text-text-secondary">
                            {formatCurrency(bet.stake)}
                          </td>
                          <td className="px-2 py-2.5 text-center">
                            <BetStatusBadge status={bet.status} />
                          </td>
                          <td className="font-numeric px-2 py-2.5 text-right font-semibold text-accent">
                            {formatSignedCurrency(bet.profitLoss)}
                          </td>
                          <td className="px-2 py-2.5 text-text-secondary">
                            {bet.note || '—'}
                          </td>
                          <td className="font-numeric pl-2 py-2.5 text-right text-text-secondary">
                            {formatDateTime(bet.placedAt)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
