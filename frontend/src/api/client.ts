/**
 * Centralny klient HTTP dla REST API backendu B.A.N.K.R.U.T.
 * Obsługuje nagłówek `Authorization: Bearer`, odpowiedzi `204 No Content`
 * oraz spójne parsowanie błędów `ErrorResponse { error, code }`.
 */

import type { ApiErrorPayload } from '../domain/types';

const AUTH_TOKEN_STORAGE_KEY = 'bankrut_access_token';

/** Bazowy URL API (pusty = ten sam origin z proxy Vite / Nginx). */
export const API_BASE_URL: string = (
  import.meta.env.VITE_API_BASE_URL ?? ''
).replace(/\/+$/, '');

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

export function subscribeUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

export function getStoredAccessToken(): string | null {
  try {
    return window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredAccessToken(token: string | null): void {
  try {
    if (token) {
      window.localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, token);
    } else {
      window.localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignorujemy brak dostępu do localStorage w restrykcyjnych trybach przeglądarki.
  }
}

/**
 * Typowany błąd zwracany przez klienta HTTP ze statusem HTTP i kodem domenowym backendu.
 */
export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  requiresAuth?: boolean;
  /** Wyłącza globalny handler 401 (np. podczas logowania lub celowej zmiany hasła). */
  skipUnauthorizedEvent?: boolean;
  signal?: AbortSignal;
}

function buildUrl(
  path: string,
  query?: Record<string, string | number | boolean | undefined | null>
): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const searchParams = new URLSearchParams();

  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== '') {
        searchParams.set(key, String(value));
      }
    }
  }

  const queryString = searchParams.toString();
  const suffix = queryString ? `?${queryString}` : '';
  return `${API_BASE_URL}${normalizedPath}${suffix}`;
}

/**
 * Buduje adres WebSocket (`/ws/agent`) z uwzględnieniem bieżącego protokołu (ws/wss) i opcjonalnego `VITE_API_BASE_URL`.
 */
export function buildAgentWsUrl(agentId: number, apiKey: string): string {
  const params = new URLSearchParams({
    agent_id: String(agentId),
    api_key: apiKey,
  });

  if (API_BASE_URL) {
    const wsOrigin = API_BASE_URL.replace(/^http:/i, 'ws:').replace(
      /^https:/i,
      'wss:'
    );
    return `${wsOrigin}/ws/agent?${params.toString()}`;
  }

  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws/agent?${params.toString()}`;
}

/**
 * Wykonuje żądanie HTTP do backendu i zwraca sparsowany obiekt JSON (lub `undefined` dla 204).
 */
export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const {
    method = 'GET',
    body,
    query,
    requiresAuth = false,
    skipUnauthorizedEvent = false,
    signal,
  } = options;

  const headers: Record<string, string> = {
    Accept: 'application/json',
  };

  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  const token = getStoredAccessToken();
  if (token && (requiresAuth || path.startsWith('/api/v1/auth') || path.startsWith('/api/v1/users'))) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(buildUrl(path, query), {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const rawText = await response.text();
  let parsedJson: unknown = undefined;
  if (rawText) {
    try {
      parsedJson = JSON.parse(rawText);
    } catch {
      parsedJson = undefined;
    }
  }

  if (!response.ok) {
    const payload = parsedJson as Partial<ApiErrorPayload> | undefined;
    const errorCode =
      typeof payload?.code === 'string'
        ? payload.code
        : `HTTP_${response.status}`;
    const errorMessage =
      typeof payload?.error === 'string' && payload.error.trim().length > 0
        ? payload.error
        : `Błąd żądania HTTP (${response.status})`;

    if (response.status === 401 && !skipUnauthorizedEvent && token) {
      unauthorizedListeners.forEach((listener) => listener());
    }

    throw new ApiClientError(response.status, errorCode, errorMessage);
  }

  return parsedJson as T;
}
