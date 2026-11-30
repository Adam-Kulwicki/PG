/**
 * Pomocniki formatowania dat, godzin oraz odliczania czasu do rozpoczęcia meczu.
 */

const DATE_TIME_FORMATTER = new Intl.DateTimeFormat('pl-PL', {
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});

const SHORT_DATE_TIME_FORMATTER = new Intl.DateTimeFormat('pl-PL', {
  day: '2-digit',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
});

const DATE_ONLY_FORMATTER = new Intl.DateTimeFormat('pl-PL', {
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
});

export function formatDateTime(isoString: string | null | undefined): string {
  if (!isoString) {
    return '—';
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return DATE_TIME_FORMATTER.format(date);
}

export function formatShortDateTime(isoString: string | null | undefined): string {
  if (!isoString) {
    return '—';
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return SHORT_DATE_TIME_FORMATTER.format(date);
}

export function formatDateOnly(isoString: string | null | undefined): string {
  if (!isoString) {
    return '—';
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return DATE_ONLY_FORMATTER.format(date);
}

/**
 * Zwraca czytelne odliczanie do startu meczu (np. "za 2 godz. 15 min") albo null dla dat z przeszłości.
 */
export function formatCountdownToMatch(
  isoString: string,
  nowMs: number = Date.now()
): string | null {
  const matchTimeMs = new Date(isoString).getTime();
  if (Number.isNaN(matchTimeMs) || matchTimeMs <= nowMs) {
    return null;
  }

  const diffMinutes = Math.floor((matchTimeMs - nowMs) / 60_000);
  if (diffMinutes < 60) {
    return `za ${Math.max(1, diffMinutes)} min`;
  }

  const diffHours = Math.floor(diffMinutes / 60);
  const remMinutes = diffMinutes % 60;
  if (diffHours < 24) {
    return remMinutes > 0 ? `za ${diffHours}h ${remMinutes}m` : `za ${diffHours}h`;
  }

  const diffDays = Math.floor(diffHours / 24);
  return diffDays === 1 ? 'za 1 dzień' : `za ${diffDays} dni`;
}

/**
 * Konwertuje wartość input[type="date"] (YYYY-MM-DD) na granicę RFC 3339 w UTC.
 */
export function toUtcRangeBoundary(
  dateInput: string,
  boundary: 'start' | 'end'
): string | undefined {
  const trimmed = dateInput.trim();
  if (!trimmed) {
    return undefined;
  }
  return boundary === 'start'
    ? `${trimmed}T00:00:00Z`
    : `${trimmed}T23:59:59Z`;
}
