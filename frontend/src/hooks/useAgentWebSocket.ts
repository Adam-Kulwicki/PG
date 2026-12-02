import { useCallback, useEffect, useRef, useState } from 'react';
import { buildAgentWsUrl } from '../api/client';
import { mapWsServerMessage } from '../api/mappers/mappers';
import type { BetSelection, WsServerMessage } from '../domain/types';
import { toDecimalRequestString } from '../utils/decimal';

export type WsConnectionState =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'error';

export interface WsLogEntry {
  id: number;
  receivedAt: string;
  direction: 'in' | 'out';
  raw: string;
  parsed?: WsServerMessage | null;
}

const MAX_LOG_ENTRIES = 120;

/**
 * Zarządza połączeniem WebSocket `/ws/agent?agent_id=...&api_key=...`,
 * parsując zdarzenia serwera i udostępniając komendy `GET_BANKROLL` oraz `PLACE_BET`.
 */
export function useAgentWebSocket() {
  const socketRef = useRef<WebSocket | null>(null);
  const [connectionState, setConnectionState] =
    useState<WsConnectionState>('disconnected');
  const [statusError, setStatusError] = useState<string | null>(null);
  const [agentName, setAgentName] = useState<string | null>(null);
  const [liveBankroll, setLiveBankroll] = useState<number | null>(null);
  const [logs, setLogs] = useState<WsLogEntry[]>([]);

  const appendLog = useCallback(
    (direction: 'in' | 'out', raw: string, parsed?: WsServerMessage | null) => {
      const entry: WsLogEntry = {
        id: Date.now() + Math.floor(Math.random() * 10_000),
        receivedAt: new Date().toISOString(),
        direction,
        raw,
        parsed,
      };
      setLogs((prev) => [entry, ...prev].slice(0, MAX_LOG_ENTRIES));
    },
    []
  );

  const disconnect = useCallback(() => {
    if (socketRef.current) {
      socketRef.current.close();
      socketRef.current = null;
    }
    setConnectionState('disconnected');
  }, []);

  const connect = useCallback(
    (agentId: number, apiKey: string) => {
      disconnect();
      setStatusError(null);
      setConnectionState('connecting');

      const wsUrl = buildAgentWsUrl(agentId, apiKey);
      const socket = new WebSocket(wsUrl);
      socketRef.current = socket;

      socket.onopen = () => {
        setConnectionState('connected');
      };

      socket.onmessage = (event) => {
        const text = typeof event.data === 'string' ? event.data : '';
        const parsed = mapWsServerMessage(text);
        appendLog('in', text, parsed);

        if (!parsed) {
          return;
        }
        if (parsed.event === 'WELCOME') {
          setAgentName(parsed.data.agentName);
          setLiveBankroll(parsed.data.currentBankroll);
        } else if (parsed.event === 'BANKROLL') {
          setLiveBankroll(parsed.data.currentBankroll);
        } else if (parsed.event === 'BET_RESULT') {
          setLiveBankroll(parsed.data.newBankroll);
        } else if (parsed.event === 'MATCH_SETTLED') {
          setLiveBankroll(parsed.data.currentBankroll);
        }
      };

      socket.onerror = () => {
        setConnectionState('error');
        setStatusError(
          'Połączenie WebSocket odrzucone lub przerwane (sprawdź agent_id, api_key oraz czy agent jest aktywny).'
        );
      };

      socket.onclose = (ev) => {
        if (socketRef.current === socket) {
          socketRef.current = null;
        }
        setConnectionState((prev) => (prev === 'error' ? 'error' : 'disconnected'));
        if (!ev.wasClean && ev.code !== 1000) {
          setStatusError(
            `Połączenie zamknięte (kod ${ev.code}). Sprawdź dane autoryzacyjne agenta.`
          );
        }
      };
    },
    [appendLog, disconnect]
  );

  const sendGetBankroll = useCallback(() => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      return;
    }
    const payload = JSON.stringify({ action: 'GET_BANKROLL' });
    socket.send(payload);
    appendLog('out', payload);
  }, [appendLog]);

  const sendPlaceBet = useCallback(
    (
      matchId: number,
      selection: BetSelection,
      stake: number,
      reasoning?: string
    ) => {
      const socket = socketRef.current;
      if (!socket || socket.readyState !== WebSocket.OPEN) {
        return;
      }
      const payload = JSON.stringify({
        action: 'PLACE_BET',
        payload: {
          match_id: matchId,
          selection,
          stake: toDecimalRequestString(stake, 2),
          reasoning: reasoning?.trim() || null,
        },
      });
      socket.send(payload);
      appendLog('out', payload);
    },
    [appendLog]
  );

  const clearLogs = useCallback(() => {
    setLogs([]);
  }, []);

  useEffect(() => {
    return () => {
      if (socketRef.current) {
        socketRef.current.close();
      }
    };
  }, []);

  return {
    connectionState,
    statusError,
    agentName,
    liveBankroll,
    logs,
    connect,
    disconnect,
    sendGetBankroll,
    sendPlaceBet,
    clearLogs,
  };
}
