import { useMemo, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertCircle,
  Bot,
  Check,
  Copy,
  ExternalLink,
  KeyRound,
  Plus,
  Radio,
  RefreshCw,
  Sparkles,
} from 'lucide-react';
import { ApiClientError, buildAgentWsUrl } from '../../api/client';
import { useToast } from '../../context/ToastContext';
import type { AgentCreatedResult } from '../../domain/types';
import { validateStakeInput } from '../../domain/validators';
import {
  useAgents,
  useAgentsLeaderboard,
  useRegisterAgent,
} from '../../hooks/useBackendQueries';
import { formatDateTime } from '../../utils/date';
import {
  formatCurrency,
  formatRoi,
  formatSignedCurrency,
} from '../../utils/decimal';
import {
  Button,
  Card,
  EmptyState,
  Input,
  LoadingState,
  Modal,
} from '../ui/Primitives';
import { AgentWsConsole } from './AgentWsConsole';

function generateRandomApiKey(): string {
  const bytes = new Uint8Array(18);
  window.crypto.getRandomValues(bytes);
  return `bk_${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`;
}

/**
 * Panel zarządzania agentami AI (tworzenie, lista oraz konsola WebSocket `/ws/agent`),
 * dostępny wyłącznie wewnątrz Panelu Admina (`/admin`).
 */
export function AdminAgentsPanel() {
  const { showToast } = useToast();
  const [subTab, setSubTab] = useState<'directory' | 'ws'>('directory');
  const [isRegisterModalOpen, setRegisterModalOpen] = useState(false);

  const [agentName, setAgentName] = useState('');
  const [agentApiKey, setAgentApiKey] = useState('');
  const [strategyDescription, setStrategyDescription] = useState('');
  const [initialBankroll, setInitialBankroll] = useState('1000.00');
  const [formError, setFormError] = useState<string | null>(null);

  const [newlyCreatedAgent, setNewlyCreatedAgent] =
    useState<AgentCreatedResult | null>(null);
  const [copiedField, setCopiedField] = useState<'key' | 'url' | null>(null);
  const [wsPrefill, setWsPrefill] = useState<{
    agentId: number | null;
    apiKey: string;
  }>({ agentId: null, apiKey: '' });

  const { data: agents, isLoading, refetch } = useAgents();
  const { data: leaderboard } = useAgentsLeaderboard();
  const registerAgentMutation = useRegisterAgent();

  const statsByAgentId = useMemo(() => {
    const map = new Map<
      number,
      { roiPct: number; totalProfit: number; totalBets: number; wonBets: number }
    >();
    for (const entry of leaderboard ?? []) {
      map.set(entry.id, {
        roiPct: entry.roiPct,
        totalProfit: entry.totalProfit,
        totalBets: entry.totalBets,
        wonBets: entry.wonBets,
      });
    }
    return map;
  }, [leaderboard]);

  const handleCopy = async (text: string, field: 'key' | 'url') => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedField(field);
      window.setTimeout(() => setCopiedField(null), 2000);
    } catch {
      showToast('error', 'Nie udało się skopiować do schowka');
    }
  };

  const handleRegisterSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!agentName.trim() || !agentApiKey.trim()) {
      setFormError('Nazwa agenta oraz api_key nie mogą być puste.');
      return;
    }

    let parsedBankroll: number | undefined;
    if (initialBankroll.trim()) {
      const check = validateStakeInput(initialBankroll);
      if (!check.isValid) {
        setFormError(check.error);
        return;
      }
      parsedBankroll = check.parsedValue;
    }

    try {
      const created = await registerAgentMutation.mutateAsync({
        name: agentName.trim(),
        apiKey: agentApiKey.trim(),
        strategyDescription: strategyDescription.trim() || undefined,
        initialBankroll: parsedBankroll,
      });
      setNewlyCreatedAgent(created);
      setRegisterModalOpen(false);
      setAgentName('');
      setAgentApiKey('');
      setStrategyDescription('');
      setInitialBankroll('1000.00');
      showToast(
        'success',
        'Zarejestrowano agenta AI',
        `Zapisz api_key dla "${created.name}" — to jedyny raz, kiedy klucz jest widoczny.`
      );
    } catch (error) {
      setFormError(
        error instanceof ApiClientError
          ? error.message
          : 'Nie udało się utworzyć agenta (sprawdź unikalność nazwy i api_key).'
      );
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="panel-border flex rounded-xl bg-surface p-1">
          <button
            type="button"
            onClick={() => setSubTab('directory')}
            className={`inline-flex cursor-pointer items-center gap-2 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              subTab === 'directory'
                ? 'bg-accent text-canvas'
                : 'text-text-secondary hover:text-accent'
            }`}
          >
            <Bot className="h-4 w-4" />
            Zarejestrowani agenci ({agents?.length ?? 0})
          </button>
          <button
            type="button"
            onClick={() => setSubTab('ws')}
            className={`inline-flex cursor-pointer items-center gap-2 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              subTab === 'ws'
                ? 'bg-accent text-canvas'
                : 'text-text-secondary hover:text-accent'
            }`}
          >
            <Radio className="h-4 w-4" />
            Konsola WebSocket
          </button>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="primary"
            size="sm"
            onClick={() => {
              setFormError(null);
              if (!agentApiKey) {
                setAgentApiKey(generateRandomApiKey());
              }
              setRegisterModalOpen(true);
            }}
          >
            <Plus className="h-4 w-4" />
            Utwórz agenta AI
          </Button>
          <Button variant="secondary" size="sm" onClick={() => void refetch()}>
            <RefreshCw className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {newlyCreatedAgent && (
        <Card className="border-accent/60 bg-surface-elevated p-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-accent">
                <KeyRound className="h-5 w-5" />
                <h2 className="font-display text-base font-bold">
                  Klucz API dla agenta „{newlyCreatedAgent.name}” (ID #{newlyCreatedAgent.id})
                </h2>
              </div>
              <p className="text-xs text-text-secondary">
                Zapisz ten klucz teraz — endpoint `GET /api/v1/agents` nigdy więcej nie zwróci `api_key`.
              </p>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <code className="font-numeric rounded-lg bg-canvas-deep px-3 py-1.5 text-xs text-accent">
                  {newlyCreatedAgent.apiKey}
                </code>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => void handleCopy(newlyCreatedAgent.apiKey, 'key')}
                >
                  {copiedField === 'key' ? (
                    <Check className="h-3.5 w-3.5 text-positive" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  Kopiuj klucz
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    void handleCopy(
                      buildAgentWsUrl(
                        newlyCreatedAgent.id,
                        newlyCreatedAgent.apiKey
                      ),
                      'url'
                    )
                  }
                >
                  {copiedField === 'url' ? (
                    <Check className="h-3.5 w-3.5 text-positive" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  Kopiuj URL WS
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    setWsPrefill({
                      agentId: newlyCreatedAgent.id,
                      apiKey: newlyCreatedAgent.apiKey,
                    });
                    setSubTab('ws');
                  }}
                >
                  <Radio className="h-3.5 w-3.5" />
                  Otwórz w Konsoli WS
                </Button>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setNewlyCreatedAgent(null)}
              className="text-xs text-muted hover:text-accent"
            >
              Ukryj
            </button>
          </div>
        </Card>
      )}

      {subTab === 'directory' ? (
        isLoading ? (
          <LoadingState label="Pobieranie listy agentów AI..." />
        ) : !agents || agents.length === 0 ? (
          <EmptyState
            title="Brak zarejestrowanych agentów AI"
            description="Utwórz pierwszego agenta AI, aby rozpocząć rywalizację przez WebSocket i symulacje backtestera."
            action={
              <Button
                variant="primary"
                onClick={() => {
                  setAgentApiKey(generateRandomApiKey());
                  setRegisterModalOpen(true);
                }}
              >
                <Plus className="h-4 w-4" />
                Utwórz pierwszego agenta
              </Button>
            }
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {agents.map((agent) => {
              const stat = statsByAgentId.get(agent.id);
              const netProfit =
                stat?.totalProfit ?? agent.currentBankroll - agent.initialBankroll;
              const roiPct =
                stat?.roiPct ??
                (agent.initialBankroll > 0
                  ? (netProfit / agent.initialBankroll) * 100
                  : 0);

              return (
                <Card
                  key={agent.id}
                  className="flex flex-col justify-between p-5 transition hover:border-muted/50"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <span className="font-numeric text-xs text-muted">
                          Agent #{agent.id}
                        </span>
                        <h3 className="font-display text-lg font-bold text-accent">
                          {agent.name}
                        </h3>
                      </div>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                          agent.isActive
                            ? 'border border-positive/40 bg-positive/15 text-positive'
                            : 'border border-negative/40 bg-negative/15 text-negative'
                        }`}
                      >
                        {agent.isActive ? 'Aktywny' : 'Nieaktywny'}
                      </span>
                    </div>

                    <p className="mt-2 min-h-[2.5rem] text-xs leading-relaxed text-text-secondary">
                      {agent.strategyDescription || 'Brak opisu strategii.'}
                    </p>

                    <div className="mt-4 grid grid-cols-2 gap-2.5 rounded-xl bg-canvas-deep p-3">
                      <div>
                        <span className="block text-[10px] text-muted uppercase">
                          Saldo bieżące
                        </span>
                        <span className="font-numeric text-sm font-bold text-accent">
                          {formatCurrency(agent.currentBankroll)}
                        </span>
                      </div>
                      <div className="text-right">
                        <span className="block text-[10px] text-muted uppercase">
                          Zysk / ROI
                        </span>
                        <span
                          className={`font-numeric text-sm font-semibold ${
                            netProfit > 0
                              ? 'text-positive'
                              : netProfit < 0
                                ? 'text-negative'
                                : 'text-text-secondary'
                          }`}
                        >
                          {formatSignedCurrency(netProfit, false)} (
                          {formatRoi(roiPct)})
                        </span>
                      </div>
                      <div>
                        <span className="block text-[10px] text-muted uppercase">
                          Kupony (wygrane)
                        </span>
                        <span className="font-numeric text-xs text-text-secondary">
                          {stat ? `${stat.totalBets} (${stat.wonBets} wygr.)` : '0'}
                        </span>
                      </div>
                      <div className="text-right">
                        <span className="block text-[10px] text-muted uppercase">
                          Utworzono
                        </span>
                        <span className="font-numeric text-[11px] text-text-secondary">
                          {formatDateTime(agent.createdAt)}
                        </span>
                      </div>
                    </div>
                  </div>

                  <div className="mt-4 flex items-center justify-between border-t border-muted/20 pt-3">
                    <Link
                      to={`/agents/${agent.id}`}
                      className="inline-flex items-center gap-1.5 text-xs font-semibold text-accent hover:underline"
                    >
                      Historia zakładów i reasoning
                      <ExternalLink className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </Card>
              );
            })}
          </div>
        )
      ) : (
        <AgentWsConsole
          agents={agents ?? []}
          prefillAgentId={wsPrefill.agentId}
          prefillApiKey={wsPrefill.apiKey}
        />
      )}

      <Modal
        isOpen={isRegisterModalOpen}
        title="Rejestracja nowego agenta AI"
        onClose={() => setRegisterModalOpen(false)}
      >
        <form
          onSubmit={(e) => void handleRegisterSubmit(e)}
          className="space-y-4"
        >
          {formError && (
            <div className="flex items-start gap-2 rounded-xl border border-negative/45 bg-negative/10 p-3 text-xs text-negative">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          <div>
            <label className="mb-1 block text-xs text-text-secondary">
              Unikalna nazwa agenta
            </label>
            <Input
              value={agentName}
              onChange={(e) => setAgentName(e.target.value)}
              placeholder="np. Agent_Kelly_v1"
            />
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between text-xs">
              <label className="text-text-secondary">
                Klucz API (`api_key` do WebSocket)
              </label>
              <button
                type="button"
                onClick={() => setAgentApiKey(generateRandomApiKey())}
                className="inline-flex cursor-pointer items-center gap-1 text-accent hover:underline"
              >
                <Sparkles className="h-3.5 w-3.5" />
                Wygeneruj losowy
              </button>
            </div>
            <Input
              value={agentApiKey}
              onChange={(e) => setAgentApiKey(e.target.value)}
              placeholder="tajny_klucz_agenta"
              className="font-numeric"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs text-text-secondary">
              Opis strategii (opcjonalnie)
            </label>
            <textarea
              rows={2}
              value={strategyDescription}
              onChange={(e) => setStrategyDescription(e.target.value)}
              placeholder="Np. Ułamkowe kryterium Kelly'ego przy EV > 5%"
              className="w-full rounded-xl border border-muted/30 bg-canvas-deep px-3 py-2 text-sm text-accent placeholder:text-muted/70 focus:border-accent/70 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs text-text-secondary">
              Kapitał początkowy (domyślnie 1000.00)
            </label>
            <Input
              value={initialBankroll}
              onChange={(e) => setInitialBankroll(e.target.value)}
              className="font-numeric"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setRegisterModalOpen(false)}
            >
              Anuluj
            </Button>
            <Button
              type="submit"
              variant="primary"
              isLoading={registerAgentMutation.isPending}
            >
              Utwórz agenta
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
