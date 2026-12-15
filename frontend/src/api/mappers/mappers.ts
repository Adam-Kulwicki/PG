/**
 * Adaptery mapujące surowe DTO backendu (`snake_case` + `Decimal` jako string/number)
 * na czyste modele domenowe frontendu (`camelCase`).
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
  BasketballTeamStats,
  BetSelection,
  BetStatus,
  FootballPreMatchElo,
  FootballTeamStats,
  HealthStatus,
  IngestStartedResult,
  MatchDetails,
  MatchItem,
  PlacedUserBetResult,
  PredictionRecord,
  SettleResult,
  UserBetRecord,
  UserLeaderboardEntry,
  UserProfile,
  UserRole,
  VirtualBetRecord,
  WsServerMessage,
} from '../../domain/types';
import {
  parseDecimal,
  parseOptionalDecimal,
  type DecimalWire,
} from '../../utils/decimal';
import type {
  AgentCreatedResponseWireDto,
  AgentLeaderboardEntryWireDto,
  AgentWireDto,
  AuthResponseWireDto,
  BacktestLeaderboardEntryWireDto,
  BacktestPlanWireDto,
  BacktestReportWireDto,
  BacktestRunSummaryWireDto,
  BasketballTeamStatsWireDto,
  BetWireDto,
  FootballPreMatchEloWireDto,
  FootballTeamStatsWireDto,
  HealthWireDto,
  IngestStartedWireDto,
  MatchDetailsWireDto,
  MatchWithDetailsWireDto,
  PlacedUserBetResponseWireDto,
  PredictionWireDto,
  SettleResponseWireDto,
  UserBetWireDto,
  UserLeaderboardEntryWireDto,
  UserProfileWireDto,
  VirtualBetWireDto,
} from '../dto/wireTypes';

function normalizeSelection(raw: string): BetSelection {
  const upper = raw.toUpperCase();
  if (upper === 'HOME' || upper === 'DRAW' || upper === 'AWAY') {
    return upper;
  }
  return 'HOME';
}

function normalizeBetStatus(raw: string): BetStatus {
  const upper = raw.toUpperCase();
  if (
    upper === 'PENDING' ||
    upper === 'WON' ||
    upper === 'LOST' ||
    upper === 'VOID'
  ) {
    return upper;
  }
  return 'PENDING';
}

function normalizeUserRole(raw: string): UserRole {
  return raw.toUpperCase() === 'ADMIN' ? 'ADMIN' : 'USER';
}

export function mapHealth(dto: HealthWireDto): HealthStatus {
  return {
    status: dto.status,
    database: dto.database,
    connectedWsAgents: dto.connected_ws_agents,
  };
}

export function mapUserProfile(dto: UserProfileWireDto): UserProfile {
  return {
    id: dto.id,
    username: dto.username,
    email: dto.email,
    role: normalizeUserRole(dto.role),
    initialBankroll: parseDecimal(dto.initial_bankroll),
    currentBankroll: parseDecimal(dto.current_bankroll),
    isActive: dto.is_active,
    createdAt: dto.created_at,
    lastLoginAt: dto.last_login_at,
  };
}

export function mapAuthSession(dto: AuthResponseWireDto): AuthSession {
  return {
    accessToken: dto.access_token,
    tokenType: dto.token_type,
    expiresIn: dto.expires_in,
    user: mapUserProfile(dto.user),
  };
}

export function mapUserBet(dto: UserBetWireDto): UserBetRecord {
  return {
    id: dto.id,
    userId: dto.user_id,
    matchId: dto.match_id,
    betSelection: normalizeSelection(dto.bet_selection),
    stake: parseDecimal(dto.stake),
    oddsTaken: parseDecimal(dto.odds_taken),
    expectedValue: parseOptionalDecimal(dto.expected_value),
    status: normalizeBetStatus(dto.status),
    profitLoss: parseDecimal(dto.profit_loss),
    note: dto.note,
    placedAt: dto.placed_at,
    settledAt: dto.settled_at,
  };
}

export function mapPlacedUserBet(
  dto: PlacedUserBetResponseWireDto
): PlacedUserBetResult {
  return {
    bet: mapUserBet(dto.bet),
    newBankroll: parseDecimal(dto.new_bankroll),
  };
}

export function mapUserLeaderboardEntry(
  dto: UserLeaderboardEntryWireDto
): UserLeaderboardEntry {
  return {
    id: dto.id,
    username: dto.username,
    initialBankroll: parseDecimal(dto.initial_bankroll),
    currentBankroll: parseDecimal(dto.current_bankroll),
    totalProfit: parseDecimal(dto.total_profit),
    roiPct: parseDecimal(dto.roi_pct),
    totalBets: dto.total_bets,
    wonBets: dto.won_bets,
  };
}

function mapFootballStats(
  dto: FootballTeamStatsWireDto | null | undefined
): FootballTeamStats | null {
  if (!dto) {
    return null;
  }
  return {
    xg: dto.xg ?? null,
    shots: dto.shots ?? null,
    shotsOnTarget: dto.shots_on_target ?? null,
    corners: dto.corners ?? null,
    fouls: dto.fouls ?? null,
    yellowCards: dto.yellow_cards ?? null,
    redCards: dto.red_cards ?? null,
  };
}

function mapFootballPreMatchElo(
  dto: FootballPreMatchEloWireDto | null | undefined
): FootballPreMatchElo | null {
  if (!dto) {
    return null;
  }
  return {
    homeElo: dto.home_elo,
    awayElo: dto.away_elo,
    eloDiff: dto.elo_diff,
    homeRank: dto.home_rank,
    awayRank: dto.away_rank,
    clubeloProbHome: dto.clubelo_prob_home ?? null,
    clubeloProbDraw: dto.clubelo_prob_draw ?? null,
    clubeloProbAway: dto.clubelo_prob_away ?? null,
  };
}

function mapBasketballStats(
  dto: BasketballTeamStatsWireDto | null | undefined
): BasketballTeamStats | null {
  if (!dto) {
    return null;
  }
  return {
    min: dto.min,
    fgm: dto.fgm,
    fga: dto.fga,
    fgPct: dto.fg_pct,
    fg3m: dto.fg3m,
    fg3a: dto.fg3a,
    fg3Pct: dto.fg3_pct,
    ftm: dto.ftm,
    fta: dto.fta,
    ftPct: dto.ft_pct,
    oreb: dto.oreb,
    dreb: dto.dreb,
    reb: dto.reb,
    ast: dto.ast,
    tov: dto.tov,
    stl: dto.stl,
    blk: dto.blk,
    blka: dto.blka,
    pf: dto.pf,
    pfd: dto.pfd,
    plusMinus: dto.plus_minus,
    offRating: dto.off_rating,
    defRating: dto.def_rating,
    netRating: dto.net_rating,
    pace: dto.pace,
    efgPct: dto.efg_pct,
    tsPct: dto.ts_pct,
    tmTovPct: dto.tm_tov_pct,
    orebPct: dto.oreb_pct,
    pie: dto.pie,
  };
}

export function mapMatchDetails(dto: MatchDetailsWireDto): MatchDetails {
  switch (dto.sport_type) {
    case 'football':
      return {
        sportType: 'football',
        htHome: dto.ht_home,
        htAway: dto.ht_away,
        round: dto.round,
        homeStats: mapFootballStats(dto.home_stats),
        awayStats: mapFootballStats(dto.away_stats),
        preMatchElo: mapFootballPreMatchElo(dto.pre_match_elo),
      };
    case 'basketball':
      return {
        sportType: 'basketball',
        quarters: dto.quarters ?? [],
        overtime: Boolean(dto.overtime),
        gameDate: dto.game_date ?? null,
        isNeutralSite: dto.is_neutral_site ?? null,
        seasonType: dto.season_type ?? null,
        homeStats: mapBasketballStats(dto.home_stats),
        awayStats: mapBasketballStats(dto.away_stats),
      };
    case 'tennis':
      return {
        sportType: 'tennis',
        surface: dto.surface,
        bestOf: dto.best_of,
        sets: dto.sets ?? [],
        homeAces: dto.home_aces,
        awayAces: dto.away_aces,
      };
    case 'cs2':
      return {
        sportType: 'cs2',
        bestOf: dto.best_of ?? null,
        tournamentName: dto.tournament_name ?? null,
        tournamentTier: dto.tournament_tier ?? null,
        maps: (dto.maps ?? []).map((item) => ({
          mapName: item.map_name,
          homeScore: item.home_score ?? null,
          awayScore: item.away_score ?? null,
          winner: item.winner ?? null,
        })),
        homeRoster: (dto.home_roster ?? []).map((player) => ({
          externalId: player.external_id ?? null,
          name: player.name,
        })),
        awayRoster: (dto.away_roster ?? []).map((player) => ({
          externalId: player.external_id ?? null,
          name: player.name,
        })),
        playerStats: (dto.player_stats ?? []).map((stat) => ({
          teamSide: stat.team_side,
          playerId: stat.player_id ?? null,
          name: stat.name,
          kills: stat.kills ?? null,
          deaths: stat.deaths ?? null,
          assists: stat.assists ?? null,
          adr: stat.adr ?? null,
          kast: stat.kast ?? null,
          kddiff: stat.kddiff ?? null,
        })),
        veto: (dto.veto ?? []).map((step) => ({
          order: step.order ?? null,
          teamSide: step.team_side,
          action: step.action,
          mapName: step.map_name,
        })),
      };
    case 'hockey':
      return {
        sportType: 'hockey',
        outcomeType: dto.outcome_type ?? null,
        gameDate: dto.game_date ?? null,
        seasonType: dto.season_type ?? null,
        isNeutralSite: dto.is_neutral_site ?? null,
      };
  }
}

export function mapMatch(dto: MatchWithDetailsWireDto): MatchItem {
  return {
    id: dto.id,
    sport: dto.sport,
    competitionCode: dto.competition_code,
    competitionName: dto.competition_name,
    season: dto.season,
    matchDate: dto.match_date,
    status: dto.status,
    homeParticipantId: dto.home_participant_id,
    homeName: dto.home_name,
    homeShortCode: dto.home_short_code,
    awayParticipantId: dto.away_participant_id,
    awayName: dto.away_name,
    awayShortCode: dto.away_short_code,
    homeScore: dto.home_score,
    awayScore: dto.away_score,
    winner: dto.winner,
    matchDetails: mapMatchDetails(dto.match_details),
    externalIds: dto.external_ids ?? {},
    oddsHome: parseOptionalDecimal(dto.odds_home),
    oddsDraw: parseOptionalDecimal(dto.odds_draw),
    oddsAway: parseOptionalDecimal(dto.odds_away),
  };
}

export function mapAgent(dto: AgentWireDto): AgentItem {
  return {
    id: dto.id,
    name: dto.name,
    strategyDescription: dto.strategy_description,
    initialBankroll: parseDecimal(dto.initial_bankroll),
    currentBankroll: parseDecimal(dto.current_bankroll),
    isActive: dto.is_active,
    createdAt: dto.created_at,
  };
}

export function mapAgentCreated(
  dto: AgentCreatedResponseWireDto
): AgentCreatedResult {
  return {
    id: dto.id,
    name: dto.name,
    apiKey: dto.api_key,
    currentBankroll: parseDecimal(dto.current_bankroll),
  };
}

export function mapAgentLeaderboardEntry(
  dto: AgentLeaderboardEntryWireDto
): AgentLeaderboardEntry {
  return {
    id: dto.id,
    name: dto.name,
    strategyDescription: dto.strategy_description,
    initialBankroll: parseDecimal(dto.initial_bankroll),
    currentBankroll: parseDecimal(dto.current_bankroll),
    totalProfit: parseDecimal(dto.total_profit),
    roiPct: parseDecimal(dto.roi_pct),
    totalBets: dto.total_bets,
    wonBets: dto.won_bets,
  };
}

export function mapAgentBet(dto: BetWireDto): AgentBetRecord {
  return {
    id: dto.id,
    agentId: dto.agent_id,
    matchId: dto.match_id,
    betSelection: normalizeSelection(dto.bet_selection),
    stake: parseDecimal(dto.stake),
    oddsTaken: parseDecimal(dto.odds_taken),
    expectedValue: parseOptionalDecimal(dto.expected_value),
    status: normalizeBetStatus(dto.status),
    profitLoss: parseDecimal(dto.profit_loss),
    reasoning: dto.reasoning,
    placedAt: dto.placed_at,
    settledAt: dto.settled_at,
  };
}

export function mapPrediction(dto: PredictionWireDto): PredictionRecord {
  return {
    id: dto.id,
    matchId: dto.match_id,
    modelId: dto.model_id,
    probHome: parseDecimal(dto.prob_home),
    probDraw: parseDecimal(dto.prob_draw),
    probAway: parseDecimal(dto.prob_away),
    extraMetrics: dto.extra_metrics ?? {},
    createdAt: dto.created_at,
  };
}

export function mapIngestStarted(
  dto: IngestStartedWireDto
): IngestStartedResult {
  return {
    started: dto.started,
    history: dto.history,
  };
}

export function mapSettleResult(dto: SettleResponseWireDto): SettleResult {
  return {
    settledBets: dto.settled_bets,
    settledAgentBets: dto.settled_agent_bets,
    settledUserBets: dto.settled_user_bets,
  };
}

export function mapBacktestPlan(dto: BacktestPlanWireDto): BacktestPlan {
  return {
    runId: dto.run_id,
    season: dto.season,
    sport: dto.sport,
    totalMatches: dto.total_matches,
    totalDays: dto.total_days,
    betWindowMs: dto.bet_window_ms,
    initialBankroll: parseOptionalDecimal(dto.initial_bankroll),
    estimatedSeconds: dto.estimated_seconds,
  };
}

export function mapBacktestLeaderboardEntry(
  dto: BacktestLeaderboardEntryWireDto
): BacktestLeaderboardEntry {
  return {
    agentId: dto.agent_id,
    agentName: dto.agent_name,
    strategyDescription: dto.strategy_description,
    initialBankroll: parseDecimal(dto.initial_bankroll),
    currentBankroll: parseDecimal(dto.current_bankroll),
    totalProfit: parseDecimal(dto.total_profit),
    roiPct: parseDecimal(dto.roi_pct),
    totalBets: dto.total_bets,
    settledBets: dto.settled_bets,
    wonBets: dto.won_bets,
    lostBets: dto.lost_bets,
    voidBets: dto.void_bets,
  };
}

export function mapVirtualBet(dto: VirtualBetWireDto): VirtualBetRecord {
  return {
    id: dto.id,
    agentId: dto.agent_id,
    matchId: dto.match_id,
    matchDate: dto.match_date,
    betSelection: normalizeSelection(dto.bet_selection),
    stake: parseDecimal(dto.stake),
    oddsTaken: parseDecimal(dto.odds_taken),
    expectedValue: parseOptionalDecimal(dto.expected_value),
    status: normalizeBetStatus(dto.status),
    profitLoss: parseDecimal(dto.profit_loss),
    bankrollAfter: parseOptionalDecimal(dto.bankroll_after),
    reasoning: dto.reasoning,
    placedAt: dto.placed_at,
    settledAt: dto.settled_at,
  };
}

export function mapBacktestRunSummary(
  dto: BacktestRunSummaryWireDto
): BacktestRunSummary {
  return {
    runId: dto.run_id,
    status: dto.status,
    season: dto.season,
    sport: dto.sport,
    totalMatches: dto.total_matches,
    totalDays: dto.total_days,
    completedDays: dto.completed_days,
    betWindowMs: dto.bet_window_ms,
    initialBankroll: parseOptionalDecimal(dto.initial_bankroll),
    totalBets: dto.total_bets,
    settledBets: dto.settled_bets,
    startedAt: dto.started_at,
    finishedAt: dto.finished_at,
    error: dto.error,
  };
}

export function mapBacktestReport(dto: BacktestReportWireDto): BacktestReport {
  return {
    runId: dto.run_id,
    status: dto.status,
    season: dto.season,
    sport: dto.sport,
    totalMatches: dto.total_matches,
    totalDays: dto.total_days,
    completedDays: dto.completed_days,
    betWindowMs: dto.bet_window_ms,
    initialBankroll: parseOptionalDecimal(dto.initial_bankroll),
    startedAt: dto.started_at,
    finishedAt: dto.finished_at,
    error: dto.error,
    leaderboard: (dto.leaderboard ?? []).map(mapBacktestLeaderboardEntry),
    bets: (dto.bets ?? []).map(mapVirtualBet),
  };
}

/**
 * Mapuje surową wiadomość JSON serwera z `/ws/agent` na bezpieczny wariant `WsServerMessage`.
 */
export function mapWsServerMessage(rawJson: string): WsServerMessage | null {
  try {
    const parsed = JSON.parse(rawJson) as {
      event?: string;
      data?: Record<string, unknown>;
    };
    const data = parsed.data ?? {};

    switch (parsed.event) {
      case 'WELCOME':
        return {
          event: 'WELCOME',
          data: {
            agentId: Number(data.agent_id),
            agentName: String(data.agent_name ?? ''),
            currentBankroll: parseDecimal(data.current_bankroll as DecimalWire),
          },
        };
      case 'MATCH_OPPORTUNITY': {
        const rawPredictions = Array.isArray(data.predictions)
          ? (data.predictions as Record<string, unknown>[])
          : [];
        return {
          event: 'MATCH_OPPORTUNITY',
          data: {
            matchId: Number(data.match_id),
            sport: String(data.sport ?? ''),
            competition: String(data.competition ?? ''),
            homeName: String(data.home_name ?? ''),
            awayName: String(data.away_name ?? ''),
            oddsHome: parseDecimal(data.odds_home as DecimalWire),
            oddsDraw: parseOptionalDecimal(
              data.odds_draw as DecimalWire | null
            ),
            oddsAway: parseDecimal(data.odds_away as DecimalWire),
            predictions: rawPredictions.map((pred) => ({
              modelName: String(pred.model_name ?? ''),
              probHome: parseDecimal(pred.prob_home as DecimalWire),
              probDraw: parseDecimal(pred.prob_draw as DecimalWire),
              probAway: parseDecimal(pred.prob_away as DecimalWire),
              extraMetrics:
                (pred.extra_metrics as Record<string, unknown>) ?? {},
            })),
          },
        };
      }
      case 'BET_RESULT':
        return {
          event: 'BET_RESULT',
          data: {
            matchId: Number(data.match_id),
            accepted: Boolean(data.accepted),
            newBankroll: parseDecimal(data.new_bankroll as DecimalWire),
            message: String(data.message ?? ''),
          },
        };
      case 'MATCH_SETTLED':
        return {
          event: 'MATCH_SETTLED',
          data: {
            matchId: Number(data.match_id),
            winner: String(data.winner ?? ''),
            betStatus: String(data.bet_status ?? ''),
            profitLoss: parseDecimal(data.profit_loss as DecimalWire),
            currentBankroll: parseDecimal(data.current_bankroll as DecimalWire),
          },
        };
      case 'BANKROLL':
        return {
          event: 'BANKROLL',
          data: {
            currentBankroll: parseDecimal(data.current_bankroll as DecimalWire),
          },
        };
      case 'BACKTEST_STARTED':
        return {
          event: 'BACKTEST_STARTED',
          data: {
            runId: Number(data.run_id),
            season: String(data.season ?? ''),
            sport: data.sport ? String(data.sport) : null,
            totalMatches: Number(data.total_matches ?? 0),
            totalDays: Number(data.total_days ?? 0),
            initialBankroll: parseOptionalDecimal(
              data.initial_bankroll as DecimalWire | null
            ),
          },
        };
      case 'BACKTEST_FINISHED': {
        const rawLeaderboard = Array.isArray(data.leaderboard)
          ? (data.leaderboard as BacktestLeaderboardEntryWireDto[])
          : [];
        return {
          event: 'BACKTEST_FINISHED',
          data: {
            runId: Number(data.run_id),
            season: String(data.season ?? ''),
            totalMatches: Number(data.total_matches ?? 0),
            settledBets: Number(data.settled_bets ?? 0),
            leaderboard: rawLeaderboard.map(mapBacktestLeaderboardEntry),
          },
        };
      }
      case 'ERROR':
        return {
          event: 'ERROR',
          data: {
            code: String(data.code ?? 'ERROR'),
            message: String(data.message ?? ''),
          },
        };
      default:
        return null;
    }
  } catch {
    return null;
  }
}
