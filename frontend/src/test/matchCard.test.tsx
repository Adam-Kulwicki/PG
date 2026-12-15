import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { LeagueOddsGroup } from '../components/matches/LeagueOddsGroup';
import { MatchCard } from '../components/matches/MatchCard';
import { BetSlipProvider, useBetSlip } from '../context/BetSlipContext';
import type { MatchItem } from '../domain/types';

function BetSlipObserver() {
  const { draft } = useBetSlip();
  return (
    <div data-testid="slip-state">
      {draft ? `${draft.match.id}:${draft.selection}:${draft.odds}` : 'empty'}
    </div>
  );
}

const SAMPLE_FOOTBALL_MATCH: MatchItem = {
  id: 101,
  sport: 'FOOTBALL',
  competitionCode: 'PL',
  competitionName: 'Premier League',
  season: '2026-2027',
  matchDate: new Date(Date.now() + 7_200_000).toISOString(),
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
    round: 'Matchday 18',
  },
  externalIds: {},
  oddsHome: 2.45,
  oddsDraw: 3.3,
  oddsAway: 2.85,
};

describe('MatchCard bookmaker odds UI', () => {
  it('renders pure 1/X/2 odds without probability percentages and updates bet slip on click', () => {
    render(
      <MemoryRouter>
        <BetSlipProvider>
          <MatchCard match={SAMPLE_FOOTBALL_MATCH} />
          <BetSlipObserver />
        </BetSlipProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Chelsea FC')).toBeInTheDocument();
    expect(screen.getByText('Arsenal FC')).toBeInTheDocument();
    expect(screen.getByText('2.45')).toBeInTheDocument();
    expect(screen.getByText('3.30')).toBeInTheDocument();
    expect(screen.getByText('2.85')).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('2.45'));
    expect(screen.getByTestId('slip-state')).toHaveTextContent('101:HOME:2.45');
  });

  it('does not expose odds-setting controls on match cards without odds', () => {
    render(
      <MemoryRouter>
        <BetSlipProvider>
          <MatchCard
            match={{
              ...SAMPLE_FOOTBALL_MATCH,
              oddsHome: null,
              oddsDraw: null,
              oddsAway: null,
            }}
          />
        </BetSlipProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Kursy wkrótce')).toBeInTheDocument();
    expect(screen.queryByText(/Wystaw kurs/i)).not.toBeInTheDocument();
  });

  it('renders grouped bookmaker league odds table and updates bet slip on click', () => {
    render(
      <MemoryRouter>
        <BetSlipProvider>
          <LeagueOddsGroup
            group={{
              key: 'FOOTBALL::PL::2026-2027',
              sport: 'FOOTBALL',
              competitionCode: 'PL',
              competitionName: 'Premier League',
              season: '2026-2027',
              hasDrawMarket: true,
              matches: [SAMPLE_FOOTBALL_MATCH],
            }}
            myBetsByMatchId={new Map()}
          />
          <BetSlipObserver />
        </BetSlipProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Premier League')).toBeInTheDocument();
    expect(screen.getByText('Chelsea FC')).toBeInTheDocument();
    expect(screen.getByText('2.85')).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('2.85'));
    expect(screen.getByTestId('slip-state')).toHaveTextContent('101:AWAY:2.85');
  });
});
