import { Link } from 'react-router-dom';
import { useMatchDetail } from '../../hooks/useBackendQueries';

/**
 * Wyświetla czytelny tytuł meczu ("Gospodarz vs Gość") dla kuponów, które w API
 * posiadają wyłącznie `match_id` — wynik jest cache'owany w TanStack Query.
 */
export function MatchLabelLink({ matchId }: { matchId: number }) {
  const { data: match, isLoading } = useMatchDetail(matchId);

  if (isLoading) {
    return (
      <span className="font-numeric text-xs text-muted">Mecz #{matchId}...</span>
    );
  }

  if (!match) {
    return (
      <Link
        to={`/matches/${matchId}`}
        className="font-numeric text-xs text-accent underline decoration-muted/50 underline-offset-2 hover:decoration-accent"
      >
        Mecz #{matchId}
      </Link>
    );
  }

  return (
    <Link
      to={`/matches/${match.id}`}
      className="group block max-w-xs transition hover:text-accent"
    >
      <span className="block truncate text-sm font-medium text-accent group-hover:underline">
        {match.homeName} <span className="text-muted">vs</span> {match.awayName}
      </span>
      <span className="block truncate text-[11px] text-text-secondary">
        {match.competitionCode} · {match.sport}
        {match.homeScore !== null && match.awayScore !== null
          ? ` · ${match.homeScore}:${match.awayScore}`
          : ''}
      </span>
    </Link>
  );
}
