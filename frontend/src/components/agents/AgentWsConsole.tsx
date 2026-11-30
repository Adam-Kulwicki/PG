import { useEffect, useState } from 'react';
import {
  AlertCircle,
  Plug,
  PlugZap,
  Send,
  Trash2,
  Wallet,
} from 'lucide-react';
import type { AgentItem, BetSelection } from '../../domain/types';
import { validateStakeInput } from '../../domain/validators';
import { useAgentWebSocket } from '../../hooks/useAgentWebSocket';
import { formatDateTime } from '../../utils/date';
import { formatCurrency, formatOdds } from '../../utils/decimal';
import { Button, Card, Input, Select } from '../ui/Primitives';

interface AgentWsConsoleProps {
  agents: AgentItem[];
  prefillAgentId?: number | null;
  prefillApiKey?: string;
}

export function AgentWsConsole({
  agents,
  prefillAgentId,
  prefillApiKey,
}: AgentWsConsoleProps) {
  const [agentIdInput, setAgentIdInput] = useState<string>(
    prefillAgentId ? String(prefillAgentId) : ''
  );
  const [apiKeyInput, setApiKeyInput] = useState<string>(prefillApiKey ?? '');

  // Formularz ręcznego PLACE_BET
  const [betMatchId, setBetMatchId] = useState<string>('');
  const [betSelection, setBetSelection] = useState<BetSelection>('HOME');
  const [betStake, setBetStake] = useState<string>('25.00');
  const [betReasoning, setBetReasoning] = useState<string>('');
  const [commandError, setCommandError] = useState<string | null>(null);

  const ws = useAgentWebSocket();

  useEffect(() => {
    if (prefillAgentId) {
      setAgentIdInput(String(prefillAgentId));
    }
    if (prefillApiKey) {
      setApiKeyInput(prefillApiKey);
    }
  }, [prefillAgentId, prefillApiKey]);

  const isConnected = ws.connectionState === 'connected';

  const handleConnect = () => {
    const parsedId = Number.parseInt(agentIdInput, 10);
    if (!Number.isFinite(parsedId) || parsedId <= 0 || !apiKeyInput.trim()) {
      setCommandError('Podaj poprawny agent_id oraz api_key.');
      return;
    }
    setCommandError(null);
    ws.connect(parsedId, apiKeyInput.trim());
  };

  const handleSendPlaceBet = () => {
    setCommandError(null);
    const parsedMatchId = Number.parseInt(betMatchId, 10);
    if (!Number.isFinite(parsedMatchId) || parsedMatchId <= 0) {
      setCommandError('Podaj poprawny identyfikator meczu (match_id).');
      return;
    }
    const stakeValidation = validateStakeInput(betStake);
    if (!stakeValidation.isValid) {
      setCommandError(stakeValidation.error);
      return;
    }
    ws.sendPlaceBet(
      parsedMatchId,
      betSelection,
      stakeValidation.parsedValue,
      betReasoning
    );
  };

  return (
    <div className="grid gap-5 lg:grid-cols-12">
      {/* Lewa kolumna: połączenie + komendy */}
      <div className="space-y-4 lg:col-span-5">
        <Card className="space-y-4 p-5">
          <div className="flex items-center justify-between border-b border-muted/20 pb-3">
            <h2 className="font-display text-base font-semibold text-accent">
              Połączenie WebSocket (`/ws/agent`)
            </h2>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                isConnected
                  ? 'border border-positive/40 bg-positive/15 text-positive'
                  : ws.connectionState === 'connecting'
                    ? 'border border-warning/40 bg-warning/15 text-warning'
                    : ws.connectionState === 'error'
                      ? 'border border-negative/45 bg-negative/15 text-negative'
                      : 'border border-muted/35 bg-canvas-deep text-text-secondary'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isConnected
                    ? 'bg-positive'
                    : ws.connectionState === 'connecting'
                      ? 'animate-pulse bg-warning'
                      : ws.connectionState === 'error'
                        ? 'bg-negative'
                        : 'bg-muted'
                }`}
              />
              {isConnected
                ? 'Połączono'
                : ws.connectionState === 'connecting'
                  ? 'Łączenie...'
                  : ws.connectionState === 'error'
                    ? 'Błąd'
                    : 'Rozłączono'}
            </span>
          </div>

          <div className="space-y-3">
            <div>
              <label className="mb-1 block text-xs text-text-secondary">
                Wybierz agenta lub wpisz `agent_id`
              </label>
              <div className="grid grid-cols-2 gap-2">
                <Select
                  value={agentIdInput}
                  onChange={(e) => setAgentIdInput(e.target.value)}
                >
                  <option value="">Wybierz z listy...</option>
                  {agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      #{agent.id} · {agent.name}
                    </option>
                  ))}
                </Select>
                <Input
                  value={agentIdInput}
                  onChange={(e) => setAgentIdInput(e.target.value)}
                  placeholder="agent_id"
                  className="font-numeric"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs text-text-secondary">
                Klucz `api_key` agenta
              </label>
              <Input
                type="password"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder="Wklej api_key zwrócony przy rejestracji"
              />
            </div>

            {ws.statusError && (
              <div className="flex items-start gap-2 rounded-xl border border-negative/45 bg-negative/10 p-3 text-xs text-negative">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{ws.statusError}</span>
              </div>
            )}

            <div className="flex gap-2">
              {!isConnected ? (
                <Button variant="primary" className="flex-1" onClick={handleConnect}>
                  <PlugZap className="h-4 w-4" />
                  Połącz agenta
                </Button>
              ) : (
                <>
                  <Button
                    variant="secondary"
                    className="flex-1"
                    onClick={ws.sendGetBankroll}
                  >
                    <Wallet className="h-4 w-4" />
                    GET_BANKROLL
                  </Button>
                  <Button variant="danger" onClick={ws.disconnect}>
                    <Plug className="h-4 w-4" />
                    Rozłącz
                  </Button>
                </>
              )}
            </div>
          </div>

          {ws.agentName && (
            <div className="flex items-center justify-between rounded-xl bg-canvas-deep px-3.5 py-2.5 text-xs">
              <span className="text-text-secondary">
                Agent: <strong className="text-accent">{ws.agentName}</strong>
              </span>
              {ws.liveBankroll !== null && (
                <span className="font-numeric font-bold text-accent">
                  Saldo: {formatCurrency(ws.liveBankroll)}
                </span>
              )}
            </div>
          )}
        </Card>

        {/* Komenda PLACE_BET */}
        <Card className="space-y-3 p-5">
          <h3 className="font-display text-sm font-semibold tracking-wide text-muted uppercase">
            Wyślij komendę `PLACE_BET`
          </h3>

          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="mb-1 block text-[11px] text-muted">match_id</label>
              <Input
                value={betMatchId}
                onChange={(e) => setBetMatchId(e.target.value)}
                placeholder="np. 4"
                className="font-numeric"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Typ</label>
              <Select
                value={betSelection}
                onChange={(e) => setBetSelection(e.target.value as BetSelection)}
              >
                <option value="HOME">HOME (1)</option>
                <option value="DRAW">DRAW (X)</option>
                <option value="AWAY">AWAY (2)</option>
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">Stawka</label>
              <Input
                value={betStake}
                onChange={(e) => setBetStake(e.target.value)}
                className="font-numeric"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-[11px] text-muted">
              Uzasadnienie (`reasoning`, opcjonalnie)
            </label>
            <Input
              value={betReasoning}
              onChange={(e) => setBetReasoning(e.target.value)}
              placeholder="Np. Test ręcznej decyzji z konsoli WS"
            />
          </div>

          {commandError && (
            <p className="text-xs text-negative">{commandError}</p>
          )}

          <Button
            variant="primary"
            className="w-full"
            disabled={!isConnected}
            onClick={handleSendPlaceBet}
          >
            <Send className="h-4 w-4" />
            Wyślij PLACE_BET
          </Button>
        </Card>
      </div>

      {/* Prawa kolumna: strumień zdarzeń */}
      <Card className="flex flex-col p-5 lg:col-span-7">
        <div className="mb-3 flex items-center justify-between border-b border-muted/20 pb-3">
          <div>
            <h2 className="font-display text-base font-semibold text-accent">
              Strumień zdarzeń na żywo
            </h2>
            <p className="text-xs text-text-secondary">
              Odbiera `WELCOME`, `MATCH_OPPORTUNITY` (Late Joiners + broadcast), `BET_RESULT`, `MATCH_SETTLED` i `BACKTEST_*`.
            </p>
          </div>
          <Button variant="ghost" size="sm" onClick={ws.clearLogs}>
            <Trash2 className="h-4 w-4" />
            Wyczyść
          </Button>
        </div>

        <div className="max-h-[540px] flex-1 space-y-2.5 overflow-y-auto pr-1">
          {ws.logs.length === 0 ? (
            <div className="rounded-xl border border-dashed border-muted/30 bg-canvas-deep/50 px-4 py-12 text-center text-xs text-text-secondary">
              Brak zdarzeń. Połącz zarejestrowanego agenta, aby zobaczyć komunikaty serwera.
            </div>
          ) : (
            ws.logs.map((entry) => {
              const parsed = entry.parsed;
              return (
                <div
                  key={entry.id}
                  className={`rounded-xl border p-3 text-xs ${
                    entry.direction === 'out'
                      ? 'border-accent/35 bg-surface-elevated'
                      : 'border-muted/25 bg-canvas-deep'
                  }`}
                >
                  <div className="mb-1.5 flex items-center justify-between gap-2">
                    <span
                      className={`font-numeric font-semibold ${
                        entry.direction === 'out'
                          ? 'text-accent'
                          : parsed?.event === 'ERROR'
                            ? 'text-negative'
                            : parsed?.event === 'MATCH_SETTLED' ||
                                parsed?.event === 'BET_RESULT'
                              ? 'text-positive'
                              : 'text-warning'
                      }`}
                    >
                      {entry.direction === 'out'
                        ? 'WYSŁANE → SERWER'
                        : parsed
                          ? `← ${parsed.event}`
                          : '← RAW'}
                    </span>
                    <span className="font-numeric text-[10px] text-muted">
                      {formatDateTime(entry.receivedAt)}
                    </span>
                  </div>

                  {parsed?.event === 'MATCH_OPPORTUNITY' ? (
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-accent">
                          #{parsed.data.matchId} · {parsed.data.homeName} vs{' '}
                          {parsed.data.awayName}
                        </span>
                        <span className="text-[11px] text-text-secondary">
                          {parsed.data.sport} · {parsed.data.competition}
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            setBetMatchId(String(parsed.data.matchId));
                            setBetSelection('HOME');
                          }}
                          className="font-numeric cursor-pointer rounded-lg border border-muted/30 bg-surface px-2.5 py-1 text-accent hover:border-accent"
                        >
                          1: {formatOdds(parsed.data.oddsHome)}
                        </button>
                        {parsed.data.oddsDraw !== null && (
                          <button
                            type="button"
                            onClick={() => {
                              setBetMatchId(String(parsed.data.matchId));
                              setBetSelection('DRAW');
                            }}
                            className="font-numeric cursor-pointer rounded-lg border border-muted/30 bg-surface px-2.5 py-1 text-accent hover:border-accent"
                          >
                            X: {formatOdds(parsed.data.oddsDraw)}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setBetMatchId(String(parsed.data.matchId));
                            setBetSelection('AWAY');
                          }}
                          className="font-numeric cursor-pointer rounded-lg border border-muted/30 bg-surface px-2.5 py-1 text-accent hover:border-accent"
                        >
                          2: {formatOdds(parsed.data.oddsAway)}
                        </button>
                        <span className="text-[10px] text-muted">
                          (kliknij kurs, aby wypełnić PLACE_BET)
                        </span>
                      </div>
                    </div>
                  ) : (
                    <pre className="font-numeric overflow-x-auto whitespace-pre-wrap break-all text-[11px] text-text-secondary">
                      {entry.raw}
                    </pre>
                  )}
                </div>
              );
            })
          )}
        </div>
      </Card>
    </div>
  );
}
