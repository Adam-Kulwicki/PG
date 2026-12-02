/**
 * Obliczenia kuponowe oraz podgląd przeliczania kursów MARKET_AVG (używany wyłącznie w panelu Lab / Predykcje).
 */

import { roundToCents } from '../utils/decimal';
import type { BetSelection, MatchItem } from './types';

export const DEFAULT_BOOKMAKER_MARGIN = 0.05;
export const MIN_BOOKMAKER_ODDS = 1.01;
export const MAX_BOOKMAKER_ODDS = 100.0;

/**
 * Oblicza potencjalną wypłatę całkowitą oraz czysty zysk netto dla pojedynczego kuponu.
 */
export function calculatePotentialReturn(
  stake: number,
  odds: number
): { totalPayout: number; netProfit: number } {
  if (!Number.isFinite(stake) || !Number.isFinite(odds) || stake <= 0 || odds <= 1) {
    return { totalPayout: 0, netProfit: 0 };
  }
  const totalPayout = roundToCents(stake * odds);
  const netProfit = roundToCents(totalPayout - stake);
  return { totalPayout, netProfit };
}

/**
 * Zwraca kurs dla wybranego typu zakładu z obiektu meczu.
 */
export function getOddsForSelection(
  match: MatchItem,
  selection: BetSelection
): number | null {
  switch (selection) {
    case 'HOME':
      return match.oddsHome;
    case 'DRAW':
      return match.oddsDraw;
    case 'AWAY':
      return match.oddsAway;
  }
}

/**
 * Sprawdza, czy mecz jest obecnie dostępny do obstawiania na giełdzie
 * (status SCHEDULED, przyszła data startu oraz dostępne kursy MARKET_AVG).
 */
export function isMatchBettable(match: MatchItem, nowMs: number = Date.now()): boolean {
  if (match.status !== 'SCHEDULED') {
    return false;
  }
  if (match.oddsHome === null || match.oddsAway === null) {
    return false;
  }
  const matchTimeMs = new Date(match.matchDate).getTime();
  return Number.isFinite(matchTimeMs) && matchTimeMs > nowMs;
}

/**
 * Zwraca czytelną etykietę polskiego typu zakładu dla wybranego meczu.
 */
export function formatSelectionLabel(
  selection: BetSelection,
  homeName?: string,
  awayName?: string
): string {
  switch (selection) {
    case 'HOME':
      return homeName ? `1 · ${homeName}` : '1 (Gospodarz)';
    case 'DRAW':
      return 'X · Remis';
    case 'AWAY':
      return awayName ? `2 · ${awayName}` : '2 (Gość)';
  }
}

/**
 * Zwraca krótki kod typu zakładu w konwencji bukmacherskiej ("1", "X", "2").
 */
export function formatSelectionShort(selection: BetSelection): string {
  switch (selection) {
    case 'HOME':
      return '1';
    case 'DRAW':
      return 'X';
    case 'AWAY':
      return '2';
  }
}

/**
 * Symuluje wyliczenie kursu MARKET_AVG po stronie backendu: O = 1 / (p * (1 + m)),
 * zaokrąglone do 2 miejsc i przycięte do [1.01, 100.00].
 * Wykorzystywane w formularzu POST /api/v1/predictions w panelu /lab.
 */
export function previewMarketOdds(
  probHome: number,
  probDraw: number,
  probAway: number,
  allowDraw: boolean,
  margin: number = DEFAULT_BOOKMAKER_MARGIN
): { oddsHome: number; oddsDraw: number | null; oddsAway: number } {
  const safeMargin = Math.max(0, margin);
  const convert = (probability: number): number => {
    if (probability <= 0) {
      return MAX_BOOKMAKER_ODDS;
    }
    const raw = 1 / (probability * (1 + safeMargin));
    const clamped = Math.min(MAX_BOOKMAKER_ODDS, Math.max(MIN_BOOKMAKER_ODDS, raw));
    return roundToCents(clamped);
  };

  return {
    oddsHome: convert(probHome),
    oddsDraw: allowDraw && probDraw > 0 ? convert(probDraw) : null,
    oddsAway: convert(probAway),
  };
}
