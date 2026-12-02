/**
 * Walidatory graniczne odzwierciedlające reguły backendu (`auth/password.rs`,
 * `domain/betting_exchange.rs`, `api/predictions.rs`), aby wychwytywać błędy formularza przed wysłaniem.
 */

export const MIN_USERNAME_LEN = 3;
export const MAX_USERNAME_LEN = 40;
export const MAX_EMAIL_LEN = 255;
export const MIN_PASSWORD_LEN = 8;
export const MAX_PASSWORD_LEN = 128;
export const MAX_BET_NOTE_LEN = 500;
export const PROBABILITY_SUM_TOLERANCE = 0.01;
export const MAX_BET_WINDOW_MS = 30_000;

const USERNAME_PATTERN = /^[A-Za-z0-9_-]+$/;
const DECIMAL_TWO_PLACES_PATTERN = /^\d+(\.\d{1,2})?$/;

export function validateUsername(raw: string): string | null {
  const trimmed = raw.trim();
  if (trimmed.length < MIN_USERNAME_LEN || trimmed.length > MAX_USERNAME_LEN) {
    return `Nazwa użytkownika musi mieć od ${MIN_USERNAME_LEN} do ${MAX_USERNAME_LEN} znaków.`;
  }
  if (!USERNAME_PATTERN.test(trimmed)) {
    return 'Dozwolone są wyłącznie litery ASCII, cyfry oraz znaki "_" i "-".';
  }
  return null;
}

export function validateEmail(raw: string): string | null {
  const normalized = raw.trim().toLowerCase();
  if (!normalized || normalized.length > MAX_EMAIL_LEN) {
    return 'Podaj poprawny adres email.';
  }
  if (/\s/.test(normalized)) {
    return 'Adres email nie może zawierać spacji.';
  }
  const parts = normalized.split('@');
  if (parts.length !== 2) {
    return 'Niepoprawny format adresu email.';
  }
  const [localPart, domainPart] = parts;
  if (
    !localPart ||
    !domainPart ||
    !domainPart.includes('.') ||
    domainPart.startsWith('.') ||
    domainPart.endsWith('.') ||
    domainPart.includes('..')
  ) {
    return 'Niepoprawny format adresu email.';
  }
  return null;
}

export function validatePassword(plain: string): string | null {
  if (plain.length < MIN_PASSWORD_LEN) {
    return `Hasło musi mieć co najmniej ${MIN_PASSWORD_LEN} znaków.`;
  }
  if (plain.length > MAX_PASSWORD_LEN) {
    return `Hasło może mieć maksymalnie ${MAX_PASSWORD_LEN} znaków.`;
  }
  return null;
}

/**
 * Waliduje stawkę kuponu (`> 0`, maks. 2 miejsca po przecinku oraz nie przekracza salda jeśli podano).
 */
export function validateStakeInput(
  rawStake: string,
  availableBankroll?: number
): { isValid: boolean; parsedValue: number; error: string | null } {
  const normalized = rawStake.trim().replace(',', '.');
  if (!normalized) {
    return { isValid: false, parsedValue: 0, error: 'Podaj stawkę zakładu.' };
  }
  if (!DECIMAL_TWO_PLACES_PATTERN.test(normalized)) {
    return {
      isValid: false,
      parsedValue: 0,
      error: 'Stawka musi być dodatnią liczbą z maksymalnie 2 miejscami po przecinku.',
    };
  }
  const parsedValue = Number.parseFloat(normalized);
  if (!Number.isFinite(parsedValue) || parsedValue <= 0) {
    return { isValid: false, parsedValue: 0, error: 'Stawka musi być większa od zera.' };
  }
  if (availableBankroll !== undefined && parsedValue > availableBankroll + 0.0001) {
    return {
      isValid: false,
      parsedValue,
      error: 'Stawka przekracza dostępne środki w portfelu.',
    };
  }
  return { isValid: true, parsedValue, error: null };
}

export function validateBetNote(note: string): string | null {
  if (note.length > MAX_BET_NOTE_LEN) {
    return `Notatka może mieć maksymalnie ${MAX_BET_NOTE_LEN} znaków.`;
  }
  return null;
}

export function validateProbabilities(
  probHome: number,
  probDraw: number,
  probAway: number
): string | null {
  const values: [string, number][] = [
    ['prob_home', probHome],
    ['prob_draw', probDraw],
    ['prob_away', probAway],
  ];
  for (const [label, value] of values) {
    if (!Number.isFinite(value) || value < 0 || value > 1) {
      return `Pole ${label} musi mieścić się w przedziale [0, 1].`;
    }
  }
  const sum = probHome + probDraw + probAway;
  if (Math.abs(sum - 1) > PROBABILITY_SUM_TOLERANCE) {
    return `Suma prawdopodobieństw (${sum.toFixed(4)}) musi wynosić 1.00 (±0.01).`;
  }
  return null;
}
