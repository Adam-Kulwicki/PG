import { useState } from 'react';
import type {
  BasketballTeamStats,
  FootballTeamStats,
  MatchItem,
} from '../../domain/types';
import { Card } from '../ui/Primitives';

interface StatComparisonRowProps {
  label: string;
  homeValue: number | null | undefined;
  awayValue: number | null | undefined;
  formatter?: (val: number) => string;
}

function StatComparisonRow({
  label,
  homeValue,
  awayValue,
  formatter = (v) => String(v),
}: StatComparisonRowProps) {
  if (
    (homeValue === null || homeValue === undefined) &&
    (awayValue === null || awayValue === undefined)
  ) {
    return null;
  }
  const h = homeValue ?? 0;
  const a = awayValue ?? 0;
  const total = Math.abs(h) + Math.abs(a);
  const homeWidth = total > 0 ? Math.max(4, Math.min(96, (Math.abs(h) / total) * 100)) : 50;

  return (
    <div className="space-y-1.5 py-2">
      <div className="flex items-center justify-between text-xs">
        <span className="font-numeric font-semibold text-accent">
          {homeValue !== null && homeValue !== undefined ? formatter(homeValue) : '—'}
        </span>
        <span className="text-text-secondary">{label}</span>
        <span className="font-numeric font-semibold text-accent">
          {awayValue !== null && awayValue !== undefined ? formatter(awayValue) : '—'}
        </span>
      </div>
      <div className="flex h-1.5 overflow-hidden rounded-full bg-canvas-deep">
        <div
          className="bg-brand-gold transition-all"
          style={{ width: `${homeWidth}%` }}
        />
        <div className="flex-1 bg-brand-terracotta/80" />
      </div>
    </div>
  );
}

function FootballDetailsView({ match }: { match: MatchItem }) {
  if (match.matchDetails.sportType !== 'football') {
    return null;
  }
  const { htHome, htAway, round, homeStats, awayStats, preMatchElo } =
    match.matchDetails;

  const hasTeamStats = Boolean(homeStats || awayStats);
  const hs: FootballTeamStats = homeStats ?? {};
  const as: FootballTeamStats = awayStats ?? {};

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2">
        <Card className="p-5">
          <h3 className="font-display text-sm font-semibold tracking-wide text-muted uppercase">
            Informacje meczowe
          </h3>
          <dl className="mt-3 space-y-2 text-sm">
            <div className="flex justify-between">
              <dt className="text-text-secondary">Kolejka / Runda</dt>
              <dd className="font-medium text-accent">{round || '—'}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-text-secondary">Wynik do przerwy (HT)</dt>
              <dd className="font-numeric font-semibold text-accent">
                {htHome !== null && htAway !== null ? `${htHome} : ${htAway}` : '—'}
              </dd>
            </div>
          </dl>
        </Card>

        {preMatchElo && (
          <Card className="p-5">
            <h3 className="font-display text-sm font-semibold tracking-wide text-muted uppercase">
              Ranking siły ClubElo (D - 1)
            </h3>
            <div className="mt-3 grid grid-cols-3 gap-2 text-center">
              <div className="rounded-xl bg-canvas-deep p-2.5">
                <span className="block truncate text-[11px] text-text-secondary">
                  {match.homeShortCode || 'Gospodarz'}
                </span>
                <span className="font-numeric mt-0.5 block text-base font-bold text-accent">
                  {preMatchElo.homeElo !== null
                    ? preMatchElo.homeElo.toFixed(1)
                    : '—'}
                </span>
                {preMatchElo.homeRank !== null && (
                  <span className="font-numeric text-[11px] text-muted">
                    #{preMatchElo.homeRank}
                  </span>
                )}
              </div>

              <div className="rounded-xl bg-canvas-deep p-2.5">
                <span className="block text-[11px] text-text-secondary">
                  Różnica
                </span>
                <span className="font-numeric mt-0.5 block text-base font-bold text-accent">
                  {preMatchElo.eloDiff !== null
                    ? `${preMatchElo.eloDiff > 0 ? '+' : ''}${preMatchElo.eloDiff.toFixed(1)}`
                    : '—'}
                </span>
                <span className="text-[11px] text-muted">Elo diff</span>
              </div>

              <div className="rounded-xl bg-canvas-deep p-2.5">
                <span className="block truncate text-[11px] text-text-secondary">
                  {match.awayShortCode || 'Gość'}
                </span>
                <span className="font-numeric mt-0.5 block text-base font-bold text-accent">
                  {preMatchElo.awayElo !== null
                    ? preMatchElo.awayElo.toFixed(1)
                    : '—'}
                </span>
                {preMatchElo.awayRank !== null && (
                  <span className="font-numeric text-[11px] text-muted">
                    #{preMatchElo.awayRank}
                  </span>
                )}
              </div>
            </div>
          </Card>
        )}
      </div>

      {hasTeamStats && (
        <Card className="p-5">
          <div className="mb-3 flex items-center justify-between border-b border-muted/20 pb-2">
            <span className="text-xs font-semibold text-accent">
              {match.homeName}
            </span>
            <h3 className="font-display text-sm font-semibold text-muted uppercase">
              Statystyki meczowe
            </h3>
            <span className="text-xs font-semibold text-accent">
              {match.awayName}
            </span>
          </div>
          <div className="divide-y divide-muted/15">
            <StatComparisonRow
              label="Expected Goals (xG)"
              homeValue={hs.xg}
              awayValue={as.xg}
              formatter={(v) => v.toFixed(2)}
            />
            <StatComparisonRow
              label="Strzały łącznie"
              homeValue={hs.shots}
              awayValue={as.shots}
            />
            <StatComparisonRow
              label="Strzały celne"
              homeValue={hs.shotsOnTarget}
              awayValue={as.shotsOnTarget}
            />
            <StatComparisonRow
              label="Rzuty rożne"
              homeValue={hs.corners}
              awayValue={as.corners}
            />
            <StatComparisonRow
              label="Faule"
              homeValue={hs.fouls}
              awayValue={as.fouls}
            />
            <StatComparisonRow
              label="Żółte kartki"
              homeValue={hs.yellowCards}
              awayValue={as.yellowCards}
            />
            <StatComparisonRow
              label="Czerwone kartki"
              homeValue={hs.redCards}
              awayValue={as.redCards}
            />
          </div>
        </Card>
      )}
    </div>
  );
}

function BasketballDetailsView({ match }: { match: MatchItem }) {
  const [statsTab, setStatsTab] = useState<'base' | 'advanced'>('base');

  if (match.matchDetails.sportType !== 'basketball') {
    return null;
  }

  const { quarters, overtime, gameDate, isNeutralSite, seasonType, homeStats, awayStats } =
    match.matchDetails;

  const hs: Partial<BasketballTeamStats> = homeStats ?? {};
  const as: Partial<BasketballTeamStats> = awayStats ?? {};
  const pct = (v: number) => `${(v <= 1 ? v * 100 : v).toFixed(1)}%`;
  const dec1 = (v: number) => v.toFixed(1);

  return (
    <div className="space-y-5">
      {/* Kwarty i metadane */}
      <Card className="p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-sm font-semibold tracking-wide text-muted uppercase">
            Przebieg kwart i metadane
          </h3>
          <div className="flex flex-wrap gap-2 text-xs">
            {seasonType && (
              <span className="rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-0.5 text-text-secondary">
                {seasonType}
              </span>
            )}
            {gameDate && (
              <span className="font-numeric rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-0.5 text-text-secondary">
                Data ligowa: {gameDate}
              </span>
            )}
            {isNeutralSite && (
              <span className="rounded-lg border border-brand-gold/40 bg-brand-gold/12 px-2.5 py-0.5 text-brand-gold">
                Teren neutralny
              </span>
            )}
            {overtime && (
              <span className="rounded-lg border border-warning/40 bg-warning/15 px-2.5 py-0.5 font-semibold text-warning">
                Dogrywka (OT)
              </span>
            )}
          </div>
        </div>

        {quarters.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-muted/25 text-xs text-muted">
                  <th className="py-2 pr-4 font-medium">Drużyna</th>
                  {quarters.map((_, index) => (
                    <th key={index} className="font-numeric px-3 py-2 text-center">
                      {index < 4 ? `Q${index + 1}` : `OT${index - 3}`}
                    </th>
                  ))}
                  <th className="font-numeric pl-3 py-2 text-right text-accent">
                    Suma
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-muted/15">
                <tr>
                  <td className="py-2.5 pr-4 font-semibold text-accent">
                    {match.homeName}
                  </td>
                  {quarters.map(([h], index) => (
                    <td
                      key={index}
                      className="font-numeric px-3 py-2.5 text-center text-text-secondary"
                    >
                      {h}
                    </td>
                  ))}
                  <td className="font-numeric pl-3 py-2.5 text-right font-bold text-accent">
                    {match.homeScore ?? '—'}
                  </td>
                </tr>
                <tr>
                  <td className="py-2.5 pr-4 font-semibold text-accent">
                    {match.awayName}
                  </td>
                  {quarters.map(([, a], index) => (
                    <td
                      key={index}
                      className="font-numeric px-3 py-2.5 text-center text-text-secondary"
                    >
                      {a}
                    </td>
                  ))}
                  <td className="font-numeric pl-3 py-2.5 text-right font-bold text-accent">
                    {match.awayScore ?? '—'}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-xs text-text-secondary">
            Brak rozbicia punktowego na kwarty dla tego spotkania.
          </p>
        )}
      </Card>

      {/* Statystyki drużynowe Base & Advanced */}
      {(homeStats || awayStats) && (
        <Card className="p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-muted/20 pb-3">
            <h3 className="font-display text-sm font-semibold text-muted uppercase">
              Statystyki zespołowe NBA
            </h3>
            <div className="flex rounded-xl bg-canvas-deep p-1">
              <button
                type="button"
                onClick={() => setStatsTab('base')}
                className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                  statsTab === 'base'
                    ? 'brand-cta font-bold'
                    : 'text-text-secondary hover:text-accent'
                }`}
              >
                Box Score (Base)
              </button>
              <button
                type="button"
                onClick={() => setStatsTab('advanced')}
                className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                  statsTab === 'advanced'
                    ? 'brand-cta font-bold'
                    : 'text-text-secondary hover:text-accent'
                }`}
              >
                Zaawansowane (Advanced)
              </button>
            </div>
          </div>

          <div className="divide-y divide-muted/15">
            {statsTab === 'base' ? (
              <>
                <StatComparisonRow label="FG%" homeValue={hs.fgPct} awayValue={as.fgPct} formatter={pct} />
                <StatComparisonRow label="Celne / Oddane z gry (FGM)" homeValue={hs.fgm} awayValue={as.fgm} formatter={dec1} />
                <StatComparisonRow label="3P%" homeValue={hs.fg3Pct} awayValue={as.fg3Pct} formatter={pct} />
                <StatComparisonRow label="Celne za 3 (3PM)" homeValue={hs.fg3m} awayValue={as.fg3m} formatter={dec1} />
                <StatComparisonRow label="FT%" homeValue={hs.ftPct} awayValue={as.ftPct} formatter={pct} />
                <StatComparisonRow label="Zbiórki łącznie (REB)" homeValue={hs.reb} awayValue={as.reb} formatter={dec1} />
                <StatComparisonRow label="Zbiórki w ataku (OREB)" homeValue={hs.oreb} awayValue={as.oreb} formatter={dec1} />
                <StatComparisonRow label="Asysty (AST)" homeValue={hs.ast} awayValue={as.ast} formatter={dec1} />
                <StatComparisonRow label="Straty (TOV)" homeValue={hs.tov} awayValue={as.tov} formatter={dec1} />
                <StatComparisonRow label="Przechwyty (STL)" homeValue={hs.stl} awayValue={as.stl} formatter={dec1} />
                <StatComparisonRow label="Bloki (BLK)" homeValue={hs.blk} awayValue={as.blk} formatter={dec1} />
                <StatComparisonRow label="Faule (PF)" homeValue={hs.pf} awayValue={as.pf} formatter={dec1} />
                <StatComparisonRow label="Plus / Minus" homeValue={hs.plusMinus} awayValue={as.plusMinus} formatter={dec1} />
              </>
            ) : (
              <>
                <StatComparisonRow label="Offensive Rating" homeValue={hs.offRating} awayValue={as.offRating} formatter={dec1} />
                <StatComparisonRow label="Defensive Rating" homeValue={hs.defRating} awayValue={as.defRating} formatter={dec1} />
                <StatComparisonRow label="Net Rating" homeValue={hs.netRating} awayValue={as.netRating} formatter={dec1} />
                <StatComparisonRow label="Tempo (Pace)" homeValue={hs.pace} awayValue={as.pace} formatter={dec1} />
                <StatComparisonRow label="eFG%" homeValue={hs.efgPct} awayValue={as.efgPct} formatter={pct} />
                <StatComparisonRow label="True Shooting (TS%)" homeValue={hs.tsPct} awayValue={as.tsPct} formatter={pct} />
                <StatComparisonRow label="Turnover % (TM_TOV%)" homeValue={hs.tmTovPct} awayValue={as.tmTovPct} formatter={pct} />
                <StatComparisonRow label="OREB%" homeValue={hs.orebPct} awayValue={as.orebPct} formatter={pct} />
                <StatComparisonRow label="PIE" homeValue={hs.pie} awayValue={as.pie} formatter={(v) => v.toFixed(3)} />
              </>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

function TennisDetailsView({ match }: { match: MatchItem }) {
  if (match.matchDetails.sportType !== 'tennis') {
    return null;
  }
  const { surface, bestOf, sets, homeAces, awayAces } = match.matchDetails;

  return (
    <div className="space-y-5">
      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-sm font-semibold text-muted uppercase">
            Tablica setów i parametry kortu
          </h3>
          <div className="flex gap-2 text-xs">
            <span className="rounded-lg border border-brand-orange/45 bg-brand-orange/15 px-2.5 py-0.5 font-medium text-brand-gold">
              Nawierzchnia: {surface || 'Nieznana'}
            </span>
            <span className="font-numeric rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-0.5 text-text-secondary">
              Best of {bestOf}
            </span>
          </div>
        </div>

        {sets.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-muted/25 text-xs text-muted">
                  <th className="py-2 pr-4 font-medium">Zawodnik</th>
                  {sets.map((_, idx) => (
                    <th key={idx} className="font-numeric px-3 py-2 text-center">
                      Set {idx + 1}
                    </th>
                  ))}
                  <th className="font-numeric pl-3 py-2 text-right text-accent">
                    Sety
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-muted/15">
                <tr>
                  <td className="py-2.5 pr-4 font-semibold text-accent">
                    {match.homeName}
                  </td>
                  {sets.map(([h], idx) => (
                    <td
                      key={idx}
                      className="font-numeric px-3 py-2.5 text-center text-text-secondary"
                    >
                      {h}
                    </td>
                  ))}
                  <td className="font-numeric pl-3 py-2.5 text-right font-bold text-accent">
                    {match.homeScore ?? '—'}
                  </td>
                </tr>
                <tr>
                  <td className="py-2.5 pr-4 font-semibold text-accent">
                    {match.awayName}
                  </td>
                  {sets.map(([, a], idx) => (
                    <td
                      key={idx}
                      className="font-numeric px-3 py-2.5 text-center text-text-secondary"
                    >
                      {a}
                    </td>
                  ))}
                  <td className="font-numeric pl-3 py-2.5 text-right font-bold text-accent">
                    {match.awayScore ?? '—'}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-xs text-text-secondary">
            Szczegółowy wynik setów będzie dostępny po rozegraniu spotkania.
          </p>
        )}

        {(homeAces !== null || awayAces !== null) && (
          <div className="mt-4 border-t border-muted/20 pt-3">
            <StatComparisonRow
              label="Asy serwisowe"
              homeValue={homeAces}
              awayValue={awayAces}
            />
          </div>
        )}
      </Card>
    </div>
  );
}

function Cs2DetailsView({ match }: { match: MatchItem }) {
  if (match.matchDetails.sportType !== 'cs2') {
    return null;
  }
  const {
    bestOf,
    tournamentName,
    tournamentTier,
    maps,
    homeRoster,
    awayRoster,
    playerStats,
    veto,
  } = match.matchDetails;

  const homePlayersStats = playerStats.filter(
    (s) => s.teamSide.toUpperCase() === 'HOME'
  );
  const awayPlayersStats = playerStats.filter(
    (s) => s.teamSide.toUpperCase() === 'AWAY'
  );

  return (
    <div className="space-y-5">
      {/* Turniej i mapy */}
      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="font-display text-sm font-semibold text-muted uppercase">
              Seria Counter-Strike 2
            </h3>
            {tournamentName && (
              <p className="mt-0.5 text-sm font-semibold text-accent">
                {tournamentName}
              </p>
            )}
          </div>
          <div className="flex gap-2 text-xs">
            {bestOf && (
              <span className="font-numeric rounded-lg border border-brand-gold/45 bg-brand-gold/12 px-2.5 py-0.5 font-semibold text-brand-gold">
                BO{bestOf}
              </span>
            )}
            {tournamentTier && (
              <span className="rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-0.5 text-text-secondary uppercase">
                Tier {tournamentTier}
              </span>
            )}
          </div>
        </div>

        {maps.length > 0 ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {maps.map((mapItem, idx) => (
              <div
                key={`${mapItem.mapName}-${idx}`}
                className="rounded-xl border border-muted/25 bg-canvas-deep p-3.5"
              >
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-accent">
                    Mapa {idx + 1}: {mapItem.mapName}
                  </span>
                  {mapItem.winner && (
                    <span className="rounded bg-surface px-1.5 py-0.5 text-[10px] font-semibold text-text-secondary">
                      {mapItem.winner === 'HOME'
                        ? match.homeShortCode || 'HOME'
                        : mapItem.winner === 'AWAY'
                          ? match.awayShortCode || 'AWAY'
                          : mapItem.winner}
                    </span>
                  )}
                </div>
                <div className="font-numeric mt-2 flex items-center justify-between text-lg font-bold text-accent">
                  <span>{mapItem.homeScore ?? '—'}</span>
                  <span className="text-xs text-muted">:</span>
                  <span>{mapItem.awayScore ?? '—'}</span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-xs text-text-secondary">
            Brak zapisanych wyników poszczególnych map.
          </p>
        )}

        {/* Veto */}
        {veto.length > 0 && (
          <div className="mt-4 border-t border-muted/20 pt-4">
            <h4 className="mb-2 text-xs font-semibold text-muted uppercase">
              Faza Veto
            </h4>
            <div className="flex flex-wrap gap-2">
              {veto.map((step, idx) => (
                <div
                  key={`${step.mapName}-${idx}`}
                  className="rounded-lg border border-muted/25 bg-canvas-deep px-2.5 py-1 text-xs"
                >
                  <span className="font-numeric mr-1 text-muted">
                    #{step.order ?? idx + 1}
                  </span>
                  <span className="font-medium text-text-secondary">
                    {step.teamSide}
                  </span>{' '}
                  <span className="uppercase text-accent">{step.action}</span>{' '}
                  <strong className="text-accent">{step.mapName}</strong>
                </div>
              ))}
            </div>
          </div>
        )}
      </Card>

      {/* Składy */}
      {(homeRoster.length > 0 || awayRoster.length > 0) && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Card className="p-5">
            <h4 className="mb-2.5 font-display text-sm font-semibold text-accent">
              Skład: {match.homeName}
            </h4>
            <div className="flex flex-wrap gap-2">
              {homeRoster.map((player) => (
                <span
                  key={`${player.externalId ?? player.name}`}
                  className="rounded-lg border border-muted/30 bg-canvas-deep px-3 py-1 text-xs font-medium text-accent"
                >
                  {player.name}
                </span>
              ))}
            </div>
          </Card>
          <Card className="p-5">
            <h4 className="mb-2.5 font-display text-sm font-semibold text-accent">
              Skład: {match.awayName}
            </h4>
            <div className="flex flex-wrap gap-2">
              {awayRoster.map((player) => (
                <span
                  key={`${player.externalId ?? player.name}`}
                  className="rounded-lg border border-muted/30 bg-canvas-deep px-3 py-1 text-xs font-medium text-accent"
                >
                  {player.name}
                </span>
              ))}
            </div>
          </Card>
        </div>
      )}

      {/* Tabela statystyk indywidualnych */}
      {playerStats.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-2">
          {[
            { teamName: match.homeName, stats: homePlayersStats },
            { teamName: match.awayName, stats: awayPlayersStats },
          ].map((group) => (
            <Card key={group.teamName} className="p-5">
              <h4 className="mb-3 font-display text-sm font-semibold text-accent">
                Statystyki graczy — {group.teamName}
              </h4>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-muted/25 text-muted">
                      <th className="py-2 pr-3 font-medium">Gracz</th>
                      <th className="font-numeric px-2 py-2 text-right">K/D/A</th>
                      <th className="font-numeric px-2 py-2 text-right">+/-</th>
                      <th className="font-numeric px-2 py-2 text-right">ADR</th>
                      <th className="font-numeric pl-2 py-2 text-right">KAST</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-muted/15">
                    {group.stats.map((row) => (
                      <tr key={`${row.teamSide}-${row.name}`}>
                        <td className="py-2 pr-3 font-medium text-accent">
                          {row.name}
                        </td>
                        <td className="font-numeric px-2 py-2 text-right text-text-secondary">
                          {row.kills ?? '—'}/{row.deaths ?? '—'}/{row.assists ?? '—'}
                        </td>
                        <td
                          className={`font-numeric px-2 py-2 text-right font-semibold ${
                            (row.kddiff ?? 0) > 0
                              ? 'text-positive'
                              : (row.kddiff ?? 0) < 0
                                ? 'text-negative'
                                : 'text-text-secondary'
                          }`}
                        >
                          {row.kddiff !== null && row.kddiff !== undefined
                            ? `${row.kddiff > 0 ? '+' : ''}${row.kddiff}`
                            : '—'}
                        </td>
                        <td className="font-numeric px-2 py-2 text-right text-accent">
                          {row.adr !== null && row.adr !== undefined
                            ? row.adr.toFixed(1)
                            : '—'}
                        </td>
                        <td className="font-numeric pl-2 py-2 text-right text-text-secondary">
                          {row.kast !== null && row.kast !== undefined
                            ? `${row.kast.toFixed(1)}%`
                            : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Tłumaczy kod zakończenia meczu NHL (`REG` / `OT` / `SO`) na czytelną etykietę po polsku.
 */
function formatHockeyOutcomeLabel(
  outcomeType: string | null | undefined
): string | null {
  const normalized = outcomeType?.trim().toUpperCase();
  if (!normalized) {
    return null;
  }
  switch (normalized) {
    case 'REG':
      return 'Czas regulaminowy (REG)';
    case 'OT':
      return 'Dogrywka (OT)';
    case 'SO':
      return 'Rzuty karne (SO)';
    default:
      return normalized;
  }
}

/**
 * Odczytuje identyfikator meczu z API NHL z mapy `externalIds`.
 */
function extractNhlGameId(externalIds: Record<string, unknown>): string | null {
  const rawId = externalIds.nhl_game_id;
  if (typeof rawId === 'number' || typeof rawId === 'string') {
    const formatted = String(rawId).trim();
    return formatted.length > 0 ? formatted : null;
  }
  return null;
}

function HockeyDetailsView({ match }: { match: MatchItem }) {
  if (match.matchDetails.sportType !== 'hockey') {
    return null;
  }

  const { outcomeType, gameDate, seasonType, isNeutralSite } =
    match.matchDetails;
  const normalizedOutcome = outcomeType?.trim().toUpperCase() ?? null;
  const outcomeLabel = formatHockeyOutcomeLabel(outcomeType);
  const isExtraTimeOutcome =
    normalizedOutcome === 'OT' || normalizedOutcome === 'SO';
  const nhlGameId = extractNhlGameId(match.externalIds);

  return (
    <div className="space-y-5">
      <Card className="p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-sm font-semibold tracking-wide text-muted uppercase">
            Parametry i rozstrzygnięcie (NHL)
          </h3>
          <div className="flex flex-wrap gap-2 text-xs">
            {seasonType && (
              <span className="rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-0.5 text-text-secondary">
                {seasonType}
              </span>
            )}
            {gameDate && (
              <span className="font-numeric rounded-lg border border-muted/30 bg-canvas-deep px-2.5 py-0.5 text-text-secondary">
                Data ligowa: {gameDate}
              </span>
            )}
            {isNeutralSite && (
              <span className="rounded-lg border border-brand-gold/40 bg-brand-gold/12 px-2.5 py-0.5 text-brand-gold">
                Teren neutralny
              </span>
            )}
            {outcomeLabel && (
              <span
                className={`rounded-lg border px-2.5 py-0.5 font-semibold ${
                  isExtraTimeOutcome
                    ? 'border-warning/40 bg-warning/15 text-warning'
                    : 'border-muted/30 bg-canvas-deep text-accent'
                }`}
              >
                {outcomeLabel}
              </span>
            )}
          </div>
        </div>

        <dl className="grid gap-x-6 gap-y-2.5 text-sm sm:grid-cols-2">
          <div className="flex justify-between gap-3 border-b border-muted/15 pb-2">
            <dt className="text-text-secondary">Sposób rozstrzygnięcia</dt>
            <dd className="font-medium text-accent">
              {outcomeLabel ?? 'Oczekuje na wynik'}
            </dd>
          </div>
          <div className="flex justify-between gap-3 border-b border-muted/15 pb-2">
            <dt className="text-text-secondary">Typ rozgrywek</dt>
            <dd className="font-medium text-accent">{seasonType ?? '—'}</dd>
          </div>
          <div className="flex justify-between gap-3 border-b border-muted/15 pb-2">
            <dt className="text-text-secondary">Data ligowa (NHL)</dt>
            <dd className="font-numeric font-medium text-accent">
              {gameDate ?? '—'}
            </dd>
          </div>
          <div className="flex justify-between gap-3 border-b border-muted/15 pb-2">
            <dt className="text-text-secondary">Rynek rozliczeniowy</dt>
            <dd className="font-medium text-accent">Rynek 12 (z OT / SO)</dd>
          </div>
          <div className="flex justify-between gap-3 border-b border-muted/15 pb-2">
            <dt className="text-text-secondary">Miejsce spotkania</dt>
            <dd className="font-medium text-accent">
              {isNeutralSite === true
                ? 'Teren neutralny'
                : isNeutralSite === false
                  ? 'Hala gospodarza'
                  : '—'}
            </dd>
          </div>
          {nhlGameId && (
            <div className="flex justify-between gap-3 border-b border-muted/15 pb-2">
              <dt className="text-text-secondary">NHL Game ID</dt>
              <dd className="font-numeric font-medium text-accent">
                {nhlGameId}
              </dd>
            </div>
          )}
        </dl>
      </Card>
    </div>
  );
}

export function MatchDetailsSections({ match }: { match: MatchItem }) {
  switch (match.matchDetails.sportType) {
    case 'football':
      return <FootballDetailsView match={match} />;
    case 'basketball':
      return <BasketballDetailsView match={match} />;
    case 'tennis':
      return <TennisDetailsView match={match} />;
    case 'cs2':
      return <Cs2DetailsView match={match} />;
    case 'hockey':
      return <HockeyDetailsView match={match} />;
  }
}
