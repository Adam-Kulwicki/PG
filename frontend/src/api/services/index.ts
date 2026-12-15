/**
 * Kompletny zestaw serwisów API pokrywający wszystkie 27 operacji REST backendu B.A.N.K.R.U.T.
 */

import type {
  AgentBetRecord,
  AgentCreatedResult,
  AgentItem,
  AgentLeaderboardEntry,
  AuthSession,
  BacktestLeaderboardEntry,
  BacktestPlan,
  BacktestReport,
  BacktestRunSummary,
  BetSelection,
  BetStatus,
  HealthStatus,
  IngestStartedResult,
  MatchItem,
  PlacedUserBetResult,
  PredictionRecord,
  SettleResult,
  UserBetRecord,
  UserLeaderboardEntry,
  UserProfile,
  VirtualBetRecord,
} from '../../domain/types';
import { toDecimalRequestString } from '../../utils/decimal';
import { apiRequest } from '../client';
import type {
  AgentCreatedResponseWireDto,
  AgentLeaderboardEntryWireDto,
  AgentWireDto,
  AuthResponseWireDto,
  BacktestLeaderboardEntryWireDto,
  BacktestPlanWireDto,
  BacktestReportWireDto,
  BacktestRunSummaryWireDto,
  BetWireDto,
  HealthWireDto,
  IngestStartedWireDto,
  MatchWithDetailsWireDto,
  PlacedUserBetResponseWireDto,
  PredictionWireDto,
  SettleResponseWireDto,
  UserBetWireDto,
  UserLeaderboardEntryWireDto,
  UserProfileWireDto,
  VirtualBetWireDto,
} from '../dto/wireTypes';
import {
  mapAgent,
  mapAgentBet,
  mapAgentCreated,
  mapAgentLeaderboardEntry,
  mapAuthSession,
  mapBacktestLeaderboardEntry,
  mapBacktestPlan,
  mapBacktestReport,
  mapBacktestRunSummary,
  mapHealth,
  mapIngestStarted,
  mapMatch,
  mapPlacedUserBet,
  mapPrediction,
  mapSettleResult,
  mapUserBet,
  mapUserLeaderboardEntry,
  mapUserProfile,
  mapVirtualBet,
} from '../mappers/mappers';

// --- 1. Health ---

export const healthApi = {
  /** GET /health */
  async getHealth(): Promise<HealthStatus> {
    const dto = await apiRequest<HealthWireDto>('/health');
    return mapHealth(dto);
  },
};

// --- 2. Auth ---

export interface RegisterPayload {
  username: string;
  email: string;
  password: string;
}

export interface LoginPayload {
  identifier: string;
  password: string;
}

export interface ChangePasswordPayload {
  currentPassword: string;
  newPassword: string;
}

export const authApi = {
  /** POST /api/v1/auth/register */
  async register(payload: RegisterPayload): Promise<AuthSession> {
    const dto = await apiRequest<AuthResponseWireDto>('/api/v1/auth/register', {
      method: 'POST',
      body: payload,
      skipUnauthorizedEvent: true,
    });
    return mapAuthSession(dto);
  },

  /** POST /api/v1/auth/login */
  async login(payload: LoginPayload): Promise<AuthSession> {
    const dto = await apiRequest<AuthResponseWireDto>('/api/v1/auth/login', {
      method: 'POST',
      body: payload,
      skipUnauthorizedEvent: true,
    });
    return mapAuthSession(dto);
  },

  /** GET /api/v1/auth/me */
  async getMe(): Promise<UserProfile> {
    const dto = await apiRequest<UserProfileWireDto>('/api/v1/auth/me', {
      requiresAuth: true,
    });
    return mapUserProfile(dto);
  },

  /** POST /api/v1/auth/logout */
  async logout(): Promise<void> {
    await apiRequest<void>('/api/v1/auth/logout', {
      method: 'POST',
      requiresAuth: true,
      skipUnauthorizedEvent: true,
    });
  },

  /** POST /api/v1/auth/change-password */
  async changePassword(payload: ChangePasswordPayload): Promise<void> {
    await apiRequest<void>('/api/v1/auth/change-password', {
      method: 'POST',
      requiresAuth: true,
      skipUnauthorizedEvent: true,
      body: {
        current_password: payload.currentPassword,
        new_password: payload.newPassword,
      },
    });
  },
};

// --- 3. Users & Human Bets ---

export interface PlaceUserBetPayload {
  matchId: number;
  selection: BetSelection;
  stake: number;
  note?: string;
}

export interface UserBetsFilter {
  status?: BetStatus | '';
  limit?: number;
  offset?: number;
}

export const usersApi = {
  /** GET /api/v1/users/leaderboard */
  async getLeaderboard(): Promise<UserLeaderboardEntry[]> {
    const list = await apiRequest<UserLeaderboardEntryWireDto[]>(
      '/api/v1/users/leaderboard'
    );
    return list.map(mapUserLeaderboardEntry);
  },

  /** POST /api/v1/users/me/bets */
  async placeMyBet(payload: PlaceUserBetPayload): Promise<PlacedUserBetResult> {
    const dto = await apiRequest<PlacedUserBetResponseWireDto>(
      '/api/v1/users/me/bets',
      {
        method: 'POST',
        requiresAuth: true,
        body: {
          match_id: payload.matchId,
          selection: payload.selection,
          stake: toDecimalRequestString(payload.stake, 2),
          note: payload.note?.trim() ? payload.note.trim() : null,
        },
      }
    );
    return mapPlacedUserBet(dto);
  },

  /** GET /api/v1/users/me/bets */
  async getMyBets(filter: UserBetsFilter = {}): Promise<UserBetRecord[]> {
    const list = await apiRequest<UserBetWireDto[]>('/api/v1/users/me/bets', {
      requiresAuth: true,
      query: {
        status: filter.status || undefined,
        limit: filter.limit,
        offset: filter.offset,
      },
    });
    return list.map(mapUserBet);
  },

  /** GET /api/v1/users/{id}/bets (wyłącznie dla roli ADMIN) */
  async getUserBetsById(
    userId: number,
    filter: UserBetsFilter = {}
  ): Promise<UserBetRecord[]> {
    const list = await apiRequest<UserBetWireDto[]>(
      `/api/v1/users/${userId}/bets`,
      {
        requiresAuth: true,
        query: {
          status: filter.status || undefined,
          limit: filter.limit,
          offset: filter.offset,
        },
      }
    );
    return list.map(mapUserBet);
  },
};

// --- 4. Matches ---

export interface MatchesQueryFilter {
  sport?: string;
  competition?: string;
  status?: string;
  season?: string;
  limit?: number;
  offset?: number;
  dateFrom?: string;
  dateTo?: string;
}

export const matchesApi = {
  /** GET /api/v1/matches */
  async listMatches(filter: MatchesQueryFilter = {}): Promise<MatchItem[]> {
    const list = await apiRequest<MatchWithDetailsWireDto[]>('/api/v1/matches', {
      query: {
        sport: filter.sport,
        competition: filter.competition,
        status: filter.status,
        season: filter.season,
        limit: filter.limit,
        offset: filter.offset,
        date_from: filter.dateFrom,
        date_to: filter.dateTo,
      },
    });
    return list.map(mapMatch);
  },

  /** GET /api/v1/matches/{id} */
  async getMatchById(matchId: number): Promise<MatchItem> {
    const dto = await apiRequest<MatchWithDetailsWireDto>(
      `/api/v1/matches/${matchId}`
    );
    return mapMatch(dto);
  },
};

// --- 5. AI Agents ---

export interface CreateAgentPayload {
  name: string;
  apiKey: string;
  strategyDescription?: string;
  initialBankroll?: number;
}

export const agentsApi = {
  /** GET /api/v1/agents */
  async listAgents(): Promise<AgentItem[]> {
    const list = await apiRequest<AgentWireDto[]>('/api/v1/agents');
    return list.map(mapAgent);
  },

  /** POST /api/v1/agents */
  async registerAgent(
    payload: CreateAgentPayload
  ): Promise<AgentCreatedResult> {
    const dto = await apiRequest<AgentCreatedResponseWireDto>('/api/v1/agents', {
      method: 'POST',
      body: {
        name: payload.name.trim(),
        api_key: payload.apiKey.trim(),
        strategy_description: payload.strategyDescription?.trim() || null,
        initial_bankroll:
          payload.initialBankroll !== undefined
            ? toDecimalRequestString(payload.initialBankroll, 2)
            : undefined,
      },
    });
    return mapAgentCreated(dto);
  },

  /** GET /api/v1/agents/leaderboard */
  async getLeaderboard(): Promise<AgentLeaderboardEntry[]> {
    const list = await apiRequest<AgentLeaderboardEntryWireDto[]>(
      '/api/v1/agents/leaderboard'
    );
    return list.map(mapAgentLeaderboardEntry);
  },

  /** GET /api/v1/agents/{id}/bets */
  async getAgentBets(agentId: number): Promise<AgentBetRecord[]> {
    const list = await apiRequest<BetWireDto[]>(`/api/v1/agents/${agentId}/bets`);
    return list.map(mapAgentBet);
  },
};

// --- 7. Predictions ---

export interface CreatePredictionPayload {
  matchId: number;
  modelName: string;
  modelVersion?: string;
  probHome: number;
  probDraw?: number;
  probAway: number;
  extraMetrics?: Record<string, unknown>;
}

export const predictionsApi = {
  /** POST /api/v1/predictions */
  async createPrediction(
    payload: CreatePredictionPayload
  ): Promise<PredictionRecord> {
    const dto = await apiRequest<PredictionWireDto>('/api/v1/predictions', {
      method: 'POST',
      body: {
        match_id: payload.matchId,
        model_name: payload.modelName.trim(),
        model_version: payload.modelVersion?.trim() || '1.0',
        prob_home: toDecimalRequestString(payload.probHome, 4),
        prob_draw:
          payload.probDraw !== undefined
            ? toDecimalRequestString(payload.probDraw, 4)
            : undefined,
        prob_away: toDecimalRequestString(payload.probAway, 4),
        extra_metrics: payload.extraMetrics ?? {},
      },
    });
    return mapPrediction(dto);
  },
};

// --- 8. Ingest / ETL ---

export type IngestSportTarget =
  | 'football'
  | 'basketball'
  | 'tennis'
  | 'cs2'
  | 'hockey'
  | 'all';

export const ingestApi = {
  /** POST /api/v1/ingest/{sport}?history=... */
  async triggerIngest(
    sport: IngestSportTarget,
    includeHistory: boolean
  ): Promise<IngestStartedResult> {
    const dto = await apiRequest<IngestStartedWireDto>(
      `/api/v1/ingest/${sport}`,
      {
        method: 'POST',
        query: {
          history: includeHistory,
        },
      }
    );
    return mapIngestStarted(dto);
  },
};

// --- 9. Simulation & Backtester ---

export interface StartBacktestPayload {
  season: string;
  sport?: string;
  betWindowMs?: number;
  initialBankroll?: number;
}

export const simulationApi = {
  /** POST /api/v1/simulation/settle */
  async settle(): Promise<SettleResult> {
    const dto = await apiRequest<SettleResponseWireDto>(
      '/api/v1/simulation/settle',
      { method: 'POST' }
    );
    return mapSettleResult(dto);
  },

  /** POST /api/v1/simulation/backtest */
  async startBacktest(payload: StartBacktestPayload): Promise<BacktestPlan> {
    const dto = await apiRequest<BacktestPlanWireDto>(
      '/api/v1/simulation/backtest',
      {
        method: 'POST',
        body: {
          season: payload.season.trim(),
          sport: payload.sport || null,
          bet_window_ms: payload.betWindowMs,
          initial_bankroll:
            payload.initialBankroll !== undefined
              ? toDecimalRequestString(payload.initialBankroll, 2)
              : null,
        },
      }
    );
    return mapBacktestPlan(dto);
  },

  /** GET /api/v1/simulation/backtest */
  async getLatestBacktest(): Promise<BacktestReport> {
    const dto = await apiRequest<BacktestReportWireDto>(
      '/api/v1/simulation/backtest'
    );
    return mapBacktestReport(dto);
  },

  /** GET /api/v1/simulation/backtest/runs */
  async listBacktestRuns(): Promise<BacktestRunSummary[]> {
    const list = await apiRequest<BacktestRunSummaryWireDto[]>(
      '/api/v1/simulation/backtest/runs'
    );
    return list.map(mapBacktestRunSummary);
  },

  /** GET /api/v1/simulation/backtest/runs/{run_id} */
  async getBacktestRun(runId: number): Promise<BacktestReport> {
    const dto = await apiRequest<BacktestReportWireDto>(
      `/api/v1/simulation/backtest/runs/${runId}`
    );
    return mapBacktestReport(dto);
  },

  /** GET /api/v1/simulation/backtest/runs/{run_id}/leaderboard */
  async getBacktestLeaderboard(
    runId: number
  ): Promise<BacktestLeaderboardEntry[]> {
    const list = await apiRequest<BacktestLeaderboardEntryWireDto[]>(
      `/api/v1/simulation/backtest/runs/${runId}/leaderboard`
    );
    return list.map(mapBacktestLeaderboardEntry);
  },

  /** GET /api/v1/simulation/backtest/runs/{run_id}/bets */
  async getBacktestBets(
    runId: number,
    agentId?: number
  ): Promise<VirtualBetRecord[]> {
    const list = await apiRequest<VirtualBetWireDto[]>(
      `/api/v1/simulation/backtest/runs/${runId}/bets`,
      {
        query: {
          agent_id: agentId,
        },
      }
    );
    return list.map(mapVirtualBet);
  },
};
