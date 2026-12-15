/**
 * Surowe typy Wire DTO (`snake_case`) odwzorowujące 1:1 specyfikację OpenAPI 3 backendu Rust/Axum.
 * Nie należy używać tych typów bezpośrednio w komponentach React — konwertuj przez `src/api/mappers/`.
 */

import type { DecimalWire } from '../../utils/decimal';

export interface HealthWireDto {
  status: string;
  database: string;
  connected_ws_agents: number;
}

export interface UserProfileWireDto {
  id: number;
  username: string;
  email: string;
  role: string;
  initial_bankroll: DecimalWire;
  current_bankroll: DecimalWire;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface AuthResponseWireDto {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserProfileWireDto;
}

export interface UserBetWireDto {
  id: number;
  user_id: number;
  match_id: number;
  bet_selection: string;
  stake: DecimalWire;
  odds_taken: DecimalWire;
  expected_value: DecimalWire | null;
  status: string;
  profit_loss: DecimalWire;
  note: string | null;
  placed_at: string;
  settled_at: string | null;
}

export interface PlacedUserBetResponseWireDto {
  bet: UserBetWireDto;
  new_bankroll: DecimalWire;
}

export interface UserLeaderboardEntryWireDto {
  id: number;
  username: string;
  initial_bankroll: DecimalWire;
  current_bankroll: DecimalWire;
  total_profit: DecimalWire;
  roi_pct: DecimalWire;
  total_bets: number;
  won_bets: number;
}

export interface FootballTeamStatsWireDto {
  xg?: number | null;
  shots?: number | null;
  shots_on_target?: number | null;
  corners?: number | null;
  fouls?: number | null;
  yellow_cards?: number | null;
  red_cards?: number | null;
}

export interface FootballPreMatchEloWireDto {
  home_elo: number | null;
  away_elo: number | null;
  elo_diff: number | null;
  home_rank: number | null;
  away_rank: number | null;
  clubelo_prob_home?: number | null;
  clubelo_prob_draw?: number | null;
  clubelo_prob_away?: number | null;
}

export interface BasketballTeamStatsWireDto {
  min: number | null;
  fgm: number | null;
  fga: number | null;
  fg_pct: number | null;
  fg3m: number | null;
  fg3a: number | null;
  fg3_pct: number | null;
  ftm: number | null;
  fta: number | null;
  ft_pct: number | null;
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
  plus_minus: number | null;
  off_rating: number | null;
  def_rating: number | null;
  net_rating: number | null;
  pace: number | null;
  efg_pct: number | null;
  ts_pct: number | null;
  tm_tov_pct: number | null;
  oreb_pct: number | null;
  pie: number | null;
}

export interface Cs2MapResultWireDto {
  map_name: string;
  home_score?: number | null;
  away_score?: number | null;
  winner?: string | null;
}

export interface Cs2PlayerWireDto {
  external_id?: number | null;
  name: string;
}

export interface Cs2PlayerStatsWireDto {
  team_side: string;
  player_id?: number | null;
  name: string;
  kills?: number | null;
  deaths?: number | null;
  assists?: number | null;
  adr?: number | null;
  kast?: number | null;
  kddiff?: number | null;
}

export interface Cs2VetoActionWireDto {
  order?: number | null;
  team_side: string;
  action: string;
  map_name: string;
}

export type MatchDetailsWireDto =
  | {
      sport_type: 'football';
      ht_home: number | null;
      ht_away: number | null;
      round: string;
      home_stats?: FootballTeamStatsWireDto | null;
      away_stats?: FootballTeamStatsWireDto | null;
      pre_match_elo?: FootballPreMatchEloWireDto | null;
    }
  | {
      sport_type: 'basketball';
      quarters: [number, number][];
      overtime: boolean;
      game_date?: string | null;
      is_neutral_site?: boolean | null;
      season_type?: string | null;
      home_stats?: BasketballTeamStatsWireDto | null;
      away_stats?: BasketballTeamStatsWireDto | null;
    }
  | {
      sport_type: 'tennis';
      surface: string;
      best_of: number;
      sets: [number, number][];
      home_aces: number | null;
      away_aces: number | null;
    }
  | {
      sport_type: 'cs2';
      best_of?: number | null;
      tournament_name?: string | null;
      tournament_tier?: string | null;
      maps?: Cs2MapResultWireDto[];
      home_roster?: Cs2PlayerWireDto[];
      away_roster?: Cs2PlayerWireDto[];
      player_stats?: Cs2PlayerStatsWireDto[];
      veto?: Cs2VetoActionWireDto[];
    }
  | {
      sport_type: 'hockey';
      outcome_type?: string | null;
      game_date?: string | null;
      season_type?: string | null;
      is_neutral_site?: boolean | null;
    };

export interface MatchWithDetailsWireDto {
  id: number;
  sport: string;
  competition_code: string;
  competition_name: string;
  season: string;
  match_date: string;
  status: string;
  home_participant_id: number;
  home_name: string;
  home_short_code: string | null;
  away_participant_id: number;
  away_name: string;
  away_short_code: string | null;
  home_score: number | null;
  away_score: number | null;
  winner: string | null;
  match_details: MatchDetailsWireDto;
  external_ids?: Record<string, unknown>;
  odds_home: DecimalWire | null;
  odds_draw: DecimalWire | null;
  odds_away: DecimalWire | null;
}

export interface AgentWireDto {
  id: number;
  name: string;
  strategy_description: string | null;
  initial_bankroll: DecimalWire;
  current_bankroll: DecimalWire;
  is_active: boolean;
  created_at: string;
}

export interface AgentCreatedResponseWireDto {
  id: number;
  name: string;
  api_key: string;
  current_bankroll: DecimalWire;
}

export interface AgentLeaderboardEntryWireDto {
  id: number;
  name: string;
  strategy_description: string | null;
  initial_bankroll: DecimalWire;
  current_bankroll: DecimalWire;
  total_profit: DecimalWire;
  roi_pct: DecimalWire;
  total_bets: number;
  won_bets: number;
}

export interface BetWireDto {
  id: number;
  agent_id: number;
  match_id: number;
  bet_selection: string;
  stake: DecimalWire;
  odds_taken: DecimalWire;
  expected_value: DecimalWire | null;
  status: string;
  profit_loss: DecimalWire;
  reasoning: string | null;
  placed_at: string;
  settled_at: string | null;
}

export interface PredictionWireDto {
  id: number;
  match_id: number;
  model_id: number;
  prob_home: DecimalWire;
  prob_draw: DecimalWire;
  prob_away: DecimalWire;
  extra_metrics: Record<string, unknown>;
  created_at: string;
}

export interface IngestStartedWireDto {
  started: string[];
  history: boolean;
}

export interface SettleResponseWireDto {
  settled_bets: number;
  settled_agent_bets: number;
  settled_user_bets: number;
}

export interface BacktestPlanWireDto {
  run_id: number;
  season: string;
  sport: string | null;
  total_matches: number;
  total_days: number;
  bet_window_ms: number;
  initial_bankroll: DecimalWire | null;
  estimated_seconds: number;
}

export interface BacktestLeaderboardEntryWireDto {
  agent_id: number;
  agent_name: string;
  strategy_description: string | null;
  initial_bankroll: DecimalWire;
  current_bankroll: DecimalWire;
  total_profit: DecimalWire;
  roi_pct: DecimalWire;
  total_bets: number;
  settled_bets: number;
  won_bets: number;
  lost_bets: number;
  void_bets: number;
}

export interface VirtualBetWireDto {
  id: number;
  agent_id: number;
  match_id: number;
  match_date: string;
  bet_selection: string;
  stake: DecimalWire;
  odds_taken: DecimalWire;
  expected_value: DecimalWire | null;
  status: string;
  profit_loss: DecimalWire;
  bankroll_after: DecimalWire | null;
  reasoning: string | null;
  placed_at: string;
  settled_at: string | null;
}

export interface BacktestRunSummaryWireDto {
  run_id: number;
  status: 'RUNNING' | 'COMPLETED' | 'FAILED';
  season: string;
  sport: string | null;
  total_matches: number;
  total_days: number;
  completed_days: number;
  bet_window_ms: number;
  initial_bankroll: DecimalWire | null;
  total_bets: number;
  settled_bets: number;
  started_at: string;
  finished_at: string | null;
  error: string | null;
}

export interface BacktestReportWireDto {
  run_id: number;
  status: 'RUNNING' | 'COMPLETED' | 'FAILED';
  season: string;
  sport: string | null;
  total_matches: number;
  total_days: number;
  completed_days: number;
  bet_window_ms: number;
  initial_bankroll: DecimalWire | null;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  leaderboard: BacktestLeaderboardEntryWireDto[];
  bets: VirtualBetWireDto[];
}
