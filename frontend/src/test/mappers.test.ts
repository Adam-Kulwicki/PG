import { describe, expect, it } from 'vitest';
import {
  mapMatch,
  mapUserBet,
  mapWsServerMessage,
} from '../api/mappers/mappers';

describe('API DTO mappers (snake_case -> camelCase)', () => {
  it('maps MatchWithDetailsWireDto with Decimal string odds and football details', () => {
    const mapped = mapMatch({
      id: 42,
      sport: 'FOOTBALL',
      competition_code: 'PL',
      competition_name: 'Premier League',
      season: '2026-2027',
      match_date: '2026-12-05T15:00:00Z',
      status: 'SCHEDULED',
      home_participant_id: 1,
      home_name: 'Chelsea FC',
      home_short_code: 'CHE',
      away_participant_id: 2,
      away_name: 'Arsenal FC',
      away_short_code: 'ARS',
      home_score: null,
      away_score: null,
      winner: null,
      match_details: {
        sport_type: 'football',
        ht_home: null,
        ht_away: null,
        round: 'Matchday 15',
        pre_match_elo: {
          home_elo: 1920.5,
          away_elo: 1960.0,
          elo_diff: -39.5,
          home_rank: 5,
          away_rank: 2,
        },
      },
      external_ids: { football_data: 5001 },
      odds_home: '2.65',
      odds_draw: '3.40',
      odds_away: '2.60',
    });

    expect(mapped.competitionCode).toBe('PL');
    expect(mapped.homeShortCode).toBe('CHE');
    expect(mapped.externalIds).toEqual({ football_data: 5001 });
    expect(mapped.oddsHome).toBe(2.65);
    expect(mapped.oddsDraw).toBe(3.4);
    expect(mapped.oddsAway).toBe(2.6);
    expect(mapped.matchDetails.sportType).toBe('football');
    if (mapped.matchDetails.sportType === 'football') {
      expect(mapped.matchDetails.preMatchElo?.homeElo).toBe(1920.5);
    }
  });

  it('maps hockey MatchWithDetailsWireDto with outcome_type and nhl_game_id', () => {
    const mapped = mapMatch({
      id: 77,
      sport: 'HOCKEY',
      competition_code: 'NHL',
      competition_name: 'NHL',
      season: '2024-2025',
      match_date: '2024-10-08T17:00:00Z',
      status: 'FINISHED',
      home_participant_id: 7,
      home_name: 'Buffalo Sabres',
      home_short_code: 'BUF',
      away_participant_id: 1,
      away_name: 'New Jersey Devils',
      away_short_code: 'NJD',
      home_score: 4,
      away_score: 3,
      winner: 'HOME',
      match_details: {
        sport_type: 'hockey',
        outcome_type: 'OT',
        game_date: '2024-10-08',
        season_type: 'Regular Season',
        is_neutral_site: true,
      },
      external_ids: { nhl_game_id: 2024020002 },
      odds_home: '1.85',
      odds_draw: null,
      odds_away: '2.05',
    });

    expect(mapped.sport).toBe('HOCKEY');
    expect(mapped.competitionCode).toBe('NHL');
    expect(mapped.externalIds).toEqual({ nhl_game_id: 2024020002 });
    expect(mapped.oddsHome).toBe(1.85);
    expect(mapped.oddsDraw).toBeNull();
    expect(mapped.oddsAway).toBe(2.05);
    expect(mapped.matchDetails.sportType).toBe('hockey');
    if (mapped.matchDetails.sportType === 'hockey') {
      expect(mapped.matchDetails.outcomeType).toBe('OT');
      expect(mapped.matchDetails.gameDate).toBe('2024-10-08');
      expect(mapped.matchDetails.seasonType).toBe('Regular Season');
      expect(mapped.matchDetails.isNeutralSite).toBe(true);
    }
  });

  it('maps UserBetWireDto financial strings cleanly', () => {
    const bet = mapUserBet({
      id: 10,
      user_id: 1,
      match_id: 42,
      bet_selection: 'HOME',
      stake: '50.00',
      odds_taken: '2.65',
      expected_value: '0.0425',
      status: 'WON',
      profit_loss: '82.50',
      note: 'Mocna forma u siebie',
      placed_at: '2026-12-01T10:00:00Z',
      settled_at: '2026-12-05T17:00:00Z',
    });

    expect(bet.stake).toBe(50);
    expect(bet.oddsTaken).toBe(2.65);
    expect(bet.expectedValue).toBe(0.0425);
    expect(bet.profitLoss).toBe(82.5);
    expect(bet.status).toBe('WON');
  });

  it('parses WebSocket MATCH_OPPORTUNITY server message', () => {
    const raw = JSON.stringify({
      event: 'MATCH_OPPORTUNITY',
      data: {
        match_id: 7,
        sport: 'BASKETBALL',
        competition: 'NBA',
        home_name: 'Boston Celtics',
        away_name: 'Los Angeles Lakers',
        odds_home: '1.65',
        odds_draw: null,
        odds_away: '2.35',
        predictions: [
          {
            model_name: 'NBA_XGB',
            prob_home: '0.58',
            prob_draw: '0.00',
            prob_away: '0.42',
            extra_metrics: { pace: 101.2 },
          },
        ],
      },
    });

    const parsed = mapWsServerMessage(raw);
    expect(parsed?.event).toBe('MATCH_OPPORTUNITY');
    if (parsed?.event === 'MATCH_OPPORTUNITY') {
      expect(parsed.data.oddsHome).toBe(1.65);
      expect(parsed.data.oddsDraw).toBeNull();
      expect(parsed.data.predictions[0]?.modelName).toBe('NBA_XGB');
    }
  });
});
