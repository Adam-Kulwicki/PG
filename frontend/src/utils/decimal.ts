/**
 * Narzędzia do bezpiecznego parsowania i formatowania wartości `rust_decimal::Decimal`.
 * Backend w Rust serializuje Decimal jako string (np. "1000.00") lub liczbę — tutaj
 * normalizujemy oba warianty i operujemy na groszach (całkowitych setnych) przy rachunkach kwotowych.
 */

export type DecimalWire = string | number;

const CURRENCY_UNIT_LABEL = 'PLN';

/**
 * Konwertuje surową wartość Decimal z API na liczbę skończoną (0 przy błędzie parsowania).
 */
export function parseDecimal(raw: DecimalWire | null | undefined): number {
  if (raw === null || raw === undefined) {
    return 0;
  }
  const parsed = typeof raw === 'number' ? raw : Number.parseFloat(raw.trim());
  return Number.isFinite(parsed) ? parsed : 0;
}

/**
 * Konwertuje opcjonalną wartość Decimal z API, zachowując `null` przy braku danych.
 */
export function parseOptionalDecimal(
  raw: DecimalWire | null | undefined
): number | null {
  if (raw === null || raw === undefined || raw === '') {
    return null;
  }
  const parsed = typeof raw === 'number' ? raw : Number.parseFloat(raw.trim());
  return Number.isFinite(parsed) ? parsed : null;
}

/**
 * Zaokrągla kwotę do dokładnie 2 miejsc po przecinku w arytmetyce setnych (ochrona przed błędem float).
 */
export function roundToCents(amount: number): number {
  return Math.round((amount + Number.EPSILON) * 100) / 100;
}

/**
 * Formatuje kwotę portfela / stawki w polskim zapisie liczbowym (np. "1 050,00 PLN").
 */
export function formatCurrency(amount: number, showUnit = true): string {
  const formatted = new Intl.NumberFormat('pl-PL', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(roundToCents(amount));
  return showUnit ? `${formatted} ${CURRENCY_UNIT_LABEL}` : formatted;
}

/**
 * Formatuje zysk/stratę netto z jawnym znakiem +/-.
 */
export function formatSignedCurrency(amount: number, showUnit = true): string {
  const rounded = roundToCents(amount);
  const sign = rounded > 0 ? '+' : '';
  return `${sign}${formatCurrency(rounded, showUnit)}`;
}

/**
 * Formatuje kurs bukmacherski do dokładnie 2 miejsc po przecinku (np. "2.15").
 */
export function formatOdds(odds: number | null | undefined): string {
  if (odds === null || odds === undefined || !Number.isFinite(odds)) {
    return '—';
  }
  return odds.toFixed(2);
}

/**
 * Formatuje wartość ROI % z jawnym znakiem +/-.
 */
export function formatRoi(roiPct: number): string {
  const sign = roiPct > 0 ? '+' : '';
  return `${sign}${roiPct.toFixed(2)}%`;
}

/**
 * Formatuje wartość oczekiwaną EV (4 miejsca po przecinku ze znakiem).
 */
export function formatExpectedValue(ev: number | null | undefined): string {
  if (ev === null || ev === undefined || !Number.isFinite(ev)) {
    return '—';
  }
  const sign = ev > 0 ? '+' : '';
  return `${sign}${(ev * 100).toFixed(2)}%`;
}

/**
 * Konwertuje liczbę z inputu na format dziesiętny z 2 miejscami (string) dla bezpiecznego wysłania do Rust Decimal.
 */
export function toDecimalRequestString(value: number, fractionDigits = 2): string {
  return value.toFixed(fractionDigits);
}
