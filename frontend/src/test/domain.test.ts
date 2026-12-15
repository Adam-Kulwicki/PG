import { describe, expect, it } from 'vitest';
import {
  calculatePotentialReturn,
  isMatchBettable,
  previewMarketOdds,
} from '../domain/odds';
import type { MatchItem } from '../domain/types';
import {
  validateBetNote,
  validateEmail,
  validatePassword,
  validateProbabilities,
  validateStakeInput,
  validateUsername,
} from '../domain/validators';
import {
  formatOdds,
  parseDecimal,
  parseOptionalDecimal,
  roundToCents,
} from '../utils/decimal';

describe('decimal helpers', () => {
  it('parses Rust Decimal wire strings and numbers cleanly', () => {
    expect(parseDecimal('1050.50')).toBe(1050.5);
    expect(parseDecimal(2.15)).toBe(2.15);
    expect(parseDecimal(null)).toBe(0);
    expect(parseOptionalDecimal(null)).toBeNull();
    expect(parseOptionalDecimal('3.40')).toBe(3.4);
  });

  it('rounds amounts to exact cents and formats bookmaker odds', () => {
    expect(roundToCents(50 * 2.155)).toBe(107.75);
    expect(formatOdds(2.1)).toBe('2.10');
    expect(formatOdds(null)).toBe('—');
  });
});

describe('domain validators', () => {
  it('validates username rules matching backend auth/password.rs', () => {
    expect(validateUsername('jan_typer-1')).toBeNull();
    expect(validateUsername('ab')).not.toBeNull();
    expect(validateUsername('jan@typer')).not.toBeNull();
  });

  it('validates email and password constraints', () => {
    expect(validateEmail('Jan@Example.com')).toBeNull();
    expect(validateEmail('zly-adres')).not.toBeNull();
    expect(validatePassword('SilneHaslo123!')).toBeNull();
    expect(validatePassword('1234567')).not.toBeNull();
  });

  it('validates bet stake precision and available bankroll', () => {
    expect(validateStakeInput('50.25', 100).isValid).toBe(true);
    expect(validateStakeInput('50.125', 100).isValid).toBe(false);
    expect(validateStakeInput('150.00', 100).isValid).toBe(false);
    expect(validateStakeInput('0', 100).isValid).toBe(false);
  });

  it('validates bet note max length and ML probabilities sum', () => {
    expect(validateBetNote('Krótka notatka')).toBeNull();
    expect(validateBetNote('x'.repeat(501))).not.toBeNull();
    expect(validateProbabilities(0.34, 0.28, 0.38)).toBeNull();
    expect(validateProbabilities(0.6, 0.3, 0.3)).not.toBeNull();
  });
});

describe('odds and coupon calculations', () => {
  it('computes total payout and net profit accurately', () => {
    const result = calculatePotentialReturn(50, 2.65);
    expect(result.totalPayout).toBe(132.5);
    expect(result.netProfit).toBe(82.5);
  });

  it('previews MARKET_AVG odds with margin and clamping', () => {
    const football = previewMarketOdds(0.5, 0.25, 0.25, true, 0.05);
    expect(football.oddsHome).toBe(1.9);
    expect(football.oddsDraw).toBe(3.81);
    expect(football.oddsAway).toBe(3.81);

    const basketball = previewMarketOdds(0.6, 0, 0.4, false, 0.05);
    expect(basketball.oddsDraw).toBeNull();
    expect(basketball.oddsHome).toBe(1.59);
    expect(basketball.oddsAway).toBe(2.38);
  });

  it('determines whether a match is bettable based on status, time and odds', () => {
    const futureIso = new Date(Date.now() + 3_600_000).toISOString();
    const match: MatchItem = {
      id: 4,
      sport: 'FOOTBALL',
      competitionCode: 'PL',
      competitionName: 'Premier League',
      season: '2026-2027',
      matchDate: futureIso,
      status: 'SCHEDULED',
      homeParticipantId: 1,
      homeName: 'Chelsea FC',
      homeShortCode: 'CHE',
      awayParticipantId: 2,
      awayName: 'Arsenal FC',
      awayShortCode: 'ARS',
      homeScore: null,
      awayScore: null,
      winner: null,
      matchDetails: {
        sportType: 'football',
        htHome: null,
        htAway: null,
        round: '12',
      },
      externalIds: {},
      oddsHome: 2.65,
      oddsDraw: 3.4,
      oddsAway: 2.6,
    };

    expect(isMatchBettable(match)).toBe(true);
    expect(isMatchBettable({ ...match, oddsHome: null })).toBe(false);
    expect(isMatchBettable({ ...match, status: 'LIVE' })).toBe(false);
    expect(
      isMatchBettable({
        ...match,
        sport: 'HOCKEY',
        competitionCode: 'NHL',
        competitionName: 'NHL',
        oddsDraw: null,
        matchDetails: { sportType: 'hockey' },
      })
    ).toBe(true);
  });
});
