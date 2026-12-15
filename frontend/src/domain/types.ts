/**
 * Czyste typy domenowe aplikacji frontendowej B.A.N.K.R.U.T. (konwencja camelCase).
 * Surowe kontrakty JSON (snake_case) z backendu są mapowane w warstwie `src/api/mappers/`.
 */

export type SportCode = 'FOOTBALL' | 'BASKETBALL' | 'TENNIS' | 'CS2' | 'HOCKEY';

export type HockeyOutcomeType = 'REG' | 'OT' | 'SO';

export type MatchStatus =
  | 'SCHEDULED'
  | 'LIVE'
  | 'FINISHED'
  | 'POSTPONED'
  | 'CANCELLED';

export type BetSelection = 'HOME' | 'DRAW' | 'AWAY';

export type BetStatus = 'PENDING' | 'WON' | 'LOST' | 'VOID';

export type UserRole = 'USER' | 'ADMIN';

export type BacktestStatus = 'RUNNING' | 'COMPLETED' | 'FAILED';

export interface ApiErrorPayload {
  error: string;
  code: string;
}

export interface HealthStatus {
  status: string;
  database: string;
  connectedWsAgents: number;
}

export interface UserProfile {
  id: number;
  username: string;
  email: string;
  role: UserRole;
  initialBankroll: number;
  currentBankroll: number;
  isActive: boolean;
  createdAt: string;
  lastLoginAt: string | null;
}

export interface AuthSession {
  accessToken: string;
  tokenType: string;
  expiresIn: number;
  user: UserProfile;
}

export interface UserBetRecord {
  id: number;
  userId: number;
  matchId: number;
  betSelection: BetSelection;
  stake: number;
  oddsTaken: number;
  expectedValue: number | null;
  status: BetStatus;
  profitLoss: number;
  note: string | null;
  placedAt: string;
  settledAt: string | null;
}

export interface PlacedUserBetResult {
  bet: UserBetRecord;
  newBankroll: number;
}

export interface UserLeaderboardEntry {
  id: number;
  username: string;
  initialBankroll: number;
  currentBankroll: number;
  totalProfit: number;
  roiPct: number;
  totalBets: number;
  wonBets: number;
}

export interface FootballTeamStats {
  xg?: number | null;
  shots?: number | null;
  shotsOnTarget?: number | null;
  corners?: number | null;
  fouls?: number | null;
  yellowCards?: number | null;
  redCards?: number | null;
}

export interface FootballPreMatchElo {
  homeElo: number | null;
  awayElo: number | null;
  eloDiff: number | null;
  homeRank: number | null;
  awayRank: number | null;
  clubeloProbHome?: number | null;
  clubeloProbDraw?: number | null;
  clubeloProbAway?: number | null;
}

export interface BasketballTeamStats {
  min: number | null;
  fgm: number | null;
  fga: number | null;
  fgPct: number | null;
  fg3m: number | null;
  fg3a: number | null;
  fg3Pct: number | null;
  ftm: number | null;
  fta: number | null;
  ftPct: number | null;
  oreb: number | null;
  dreb: number | null;
  reb: number | null;
  ast: number | null;
  tov: number | null;
  stl: number | null;
  blk: number | null;
  blka: number | null;
  pf: number | null;
  pfd: number | null;
  plusMinus: number | null;
  offRating: number | null;
  defRating: number | null;
  netRating: number | null;
  pace: number | null;
  efgPct: number | null;
  tsPct: number | null;
  tmTovPct: number | null;
  orebPct: number | null;
  pie: number | null;
}

export interface Cs2MapResult {
  mapName: string;
  homeScore?: number | null;
  awayScore?: number | null;
  winner?: string | null;
}

export interface Cs2Player {
  externalId?: number | null;
  name: string;
}

export interface Cs2PlayerStats {
  teamSide: string;
  playerId?: number | null;
  name: string;
  kills?: number | null;
  deaths?: number | null;
  assists?: number | null;
  adr?: number | null;
  kast?: number | null;
  kddiff?: number | null;
}

export interface Cs2VetoAction {
  order?: number | null;
  teamSide: string;
  action: string;
  mapName: string;
}

export type MatchDetails =
  | {
      sportType: 'football';
      htHome: number | null;
      htAway: number | null;
      round: string;
      homeStats?: FootballTeamStats | null;
      awayStats?: FootballTeamStats | null;
      preMatchElo?: FootballPreMatchElo | null;
    }
  | {
      sportType: 'basketball';
      quarters: [number, number][];
      overtime: boolean;
      gameDate?: string | null;
      isNeutralSite?: boolean | null;
      seasonType?: string | null;
      homeStats?: BasketballTeamStats | null;
      awayStats?: BasketballTeamStats | null;
    }
  | {
      sportType: 'tennis';
      surface: string;
      bestOf: number;
      sets: [number, number][];
      homeAces: number | null;
      awayAces: number | null;
    }
  | {
      sportType: 'cs2';
      bestOf?: number | null;
      tournamentName?: string | null;
      tournamentTier?: string | null;
      maps: Cs2MapResult[];
      homeRoster: Cs2Player[];
      awayRoster: Cs2Player[];
      playerStats: Cs2PlayerStats[];
      veto: Cs2VetoAction[];
    }
  | {
      sportType: 'hockey';
      outcomeType?: HockeyOutcomeType | string | null;
      gameDate?: string | null;
      seasonType?: string | null;
      isNeutralSite?: boolean | null;
    };

export interface MatchItem {
  id: number;
  sport: SportCode | string;
  competitionCode: string;
  competitionName: string;
  season: string;
  matchDate: string;
  status: MatchStatus | string;
  homeParticipantId: number;
  homeName: string;
  homeShortCode: string | null;
  awayParticipantId: number;
  awayName: string;
  awayShortCode: string | null;
  homeScore: number | null;
  awayScore: number | null;
  winner: string | null;
  matchDetails: MatchDetails;
  externalIds: Record<string, unknown>;
  oddsHome: number | null;
  oddsDraw: number | null;
  oddsAway: number | null;
}

export interface AgentItem {
  id: number;
  name: string;
  strategyDescription: string | null;
  initialBankroll: number;
  currentBankroll: number;
  isActive: boolean;
  createdAt: string;
}

export interface AgentCreatedResult {
  id: number;
  name: string;
  apiKey: string;
  currentBankroll: number;
}

export interface AgentLeaderboardEntry {
  id: number;
  name: string;
  strategyDescription: string | null;
  initialBankroll: number;
  currentBankroll: number;
  totalProfit: number;
  roiPct: number;
  totalBets: number;
  wonBets: number;
}

export interface AgentBetRecord {
  id: number;
  agentId: number;
  matchId: number;
  betSelection: BetSelection;
  stake: number;
  oddsTaken: number;
  expectedValue: number | null;
  status: BetStatus;
  profitLoss: number;
  reasoning: string | null;
  placedAt: string;
  settledAt: string | null;
}

export interface PredictionRecord {
  id: number;
  matchId: number;
  modelId: number;
  probHome: number;
  probDraw: number;
  probAway: number;
  extraMetrics: Record<string, unknown>;
  createdAt: string;
}

export interface IngestStartedResult {
  started: string[];
  history: boolean;
}

export interface SettleResult {
  settledBets: number;
  settledAgentBets: number;
  settledUserBets: number;
}

export interface BacktestPlan {
  runId: number;
  season: string;
  sport: string | null;
  totalMatches: number;
  totalDays: number;
  betWindowMs: number;
  initialBankroll: number | null;
  estimatedSeconds: number;
}

export interface BacktestLeaderboardEntry {
  agentId: number;
  agentName: string;
  strategyDescription: string | null;
  initialBankroll: number;
  currentBankroll: number;
  totalProfit: number;
  roiPct: number;
  totalBets: number;
  settledBets: number;
  wonBets: number;
  lostBets: number;
  voidBets: number;
}

export interface VirtualBetRecord {
  id: number;
  agentId: number;
  matchId: number;
  matchDate: string;
  betSelection: BetSelection;
  stake: number;
  oddsTaken: number;
  expectedValue: number | null;
  status: BetStatus;
  profitLoss: number;
  bankrollAfter: number | null;
  reasoning: string | null;
  placedAt: string;
  settledAt: string | null;
}

export interface BacktestRunSummary {
  runId: number;
  status: BacktestStatus;
  season: string;
  sport: string | null;
  totalMatches: number;
  totalDays: number;
  completedDays: number;
  betWindowMs: number;
  initialBankroll: number | null;
  totalBets: number;
  settledBets: number;
  startedAt: string;
  finishedAt: string | null;
  error: string | null;
}

export interface BacktestReport {
  runId: number;
  status: BacktestStatus;
  season: string;
  sport: string | null;
  totalMatches: number;
  totalDays: number;
  completedDays: number;
  betWindowMs: number;
  initialBankroll: number | null;
  startedAt: string;
  finishedAt: string | null;
  error: string | null;
  leaderboard: BacktestLeaderboardEntry[];
  bets: VirtualBetRecord[];
}

export interface WsModelPredictionSummary {
  modelName: string;
  probHome: number;
  probDraw: number;
  probAway: number;
  extraMetrics: Record<string, unknown>;
}

export type WsServerMessage =
  | {
      event: 'WELCOME';
      data: {
        agentId: number;
        agentName: string;
        currentBankroll: number;
      };
    }
  | {
      event: 'MATCH_OPPORTUNITY';
      data: {
        matchId: number;
        sport: string;
        competition: string;
        homeName: string;
        awayName: string;
        oddsHome: number;
        oddsDraw: number | null;
        oddsAway: number;
        predictions: WsModelPredictionSummary[];
      };
    }
  | {
      event: 'BET_RESULT';
      data: {
        matchId: number;
        accepted: boolean;
        newBankroll: number;
        message: string;
      };
    }
  | {
      event: 'MATCH_SETTLED';
      data: {
        matchId: number;
        winner: string;
        betStatus: string;
        profitLoss: number;
        currentBankroll: number;
      };
    }
  | {
      event: 'BANKROLL';
      data: {
        currentBankroll: number;
      };
    }
  | {
      event: 'BACKTEST_STARTED';
      data: {
        runId: number;
        season: string;
        sport: string | null;
        totalMatches: number;
        totalDays: number;
        initialBankroll: number | null;
      };
    }
  | {
      event: 'BACKTEST_FINISHED';
      data: {
        runId: number;
        season: string;
        totalMatches: number;
        settledBets: number;
        leaderboard: BacktestLeaderboardEntry[];
      };
    }
  | {
      event: 'ERROR';
      data: {
        code: string;
        message: string;
      };
    };
