import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { LeagueOddsGroup } from '../components/matches/LeagueOddsGroup';
import { MatchCard } from '../components/matches/MatchCard';
import { MatchDetailsSections } from '../components/matches/MatchDetailsSections';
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

const SAMPLE_HOCKEY_MATCH: MatchItem = {
  id: 202,
  sport: 'HOCKEY',
  competitionCode: 'NHL',
  competitionName: 'NHL',
  season: '2026-2027',
  matchDate: new Date(Date.now() + 7_200_000).toISOString(),
  status: 'SCHEDULED',
  homeParticipantId: 59,
  homeName: 'Utah Mammoth',
  homeShortCode: 'UTA',
  awayParticipantId: 16,
  awayName: 'Chicago Blackhawks',
  awayShortCode: 'CHI',
  homeScore: null,
  awayScore: null,
  winner: null,
  matchDetails: {
    sportType: 'hockey',
    outcomeType: null,
    gameDate: '2026-10-09',
    seasonType: 'Regular Season',
    isNeutralSite: false,
  },
  externalIds: { nhl_game_id: 2026020004 },
  oddsHome: 1.75,
  oddsDraw: null,
  oddsAway: 2.15,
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

  it('renders hockey 1/2 market without draw column and displays OT badge for finished NHL games', () => {
    render(
      <MemoryRouter>
        <BetSlipProvider>
          <MatchCard match={SAMPLE_HOCKEY_MATCH} />
          <BetSlipObserver />
        </BetSlipProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Hokej')).toBeInTheDocument();
    expect(screen.getByText('Utah Mammoth')).toBeInTheDocument();
    expect(screen.getByText('1.75')).toBeInTheDocument();
    expect(screen.getByText('2.15')).toBeInTheDocument();
    expect(screen.queryByText('X')).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('1.75'));
    expect(screen.getByTestId('slip-state')).toHaveTextContent('202:HOME:1.75');
  });

  it('renders NHL league group with Koniec (OT) status and HockeyDetailsView metadata', () => {
    const finishedOvertimeMatch: MatchItem = {
      ...SAMPLE_HOCKEY_MATCH,
      status: 'FINISHED',
      homeScore: 4,
      awayScore: 3,
      winner: 'HOME',
      matchDetails: {
        sportType: 'hockey',
        outcomeType: 'OT',
        gameDate: '2026-04-20',
        seasonType: 'Playoffs',
        isNeutralSite: true,
      },
    };

    render(
      <MemoryRouter>
        <BetSlipProvider>
          <LeagueOddsGroup
            group={{
              key: 'HOCKEY::NHL::2026-2027',
              sport: 'HOCKEY',
              competitionCode: 'NHL',
              competitionName: 'NHL',
              season: '2026-2027',
              hasDrawMarket: false,
              matches: [finishedOvertimeMatch],
            }}
            myBetsByMatchId={new Map()}
          />
          <MatchDetailsSections match={finishedOvertimeMatch} />
        </BetSlipProvider>
      </MemoryRouter>
    );

    expect(screen.getByText(/Koniec \(OT\)/)).toBeInTheDocument();
    expect(screen.getByText('Parametry i rozstrzygnięcie (NHL)')).toBeInTheDocument();
    expect(screen.getAllByText('Dogrywka (OT)').length).toBeGreaterThan(0);
    expect(screen.getByText('Data ligowa: 2026-04-20')).toBeInTheDocument();
    expect(screen.getAllByText('Playoffs').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Teren neutralny').length).toBeGreaterThan(0);
    expect(screen.getByText('2026020004')).toBeInTheDocument();
  });
});
