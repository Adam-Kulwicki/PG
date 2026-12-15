import {
  Crosshair,
  Dribbble,
  Snowflake,
  Trophy,
  Volleyball,
} from 'lucide-react';

export interface LeagueEntry {
  code: string;
  name: string;
  sport: string;
}

export interface SportTreeItem {
  code: string;
  label: string;
  icon: typeof Trophy;
  leagues: LeagueEntry[];
}

export const POPULAR_LEAGUES: LeagueEntry[] = [
  { code: 'PL', name: 'Premier League', sport: 'FOOTBALL' },
  { code: 'PD', name: 'La Liga', sport: 'FOOTBALL' },
  { code: 'BL1', name: 'Bundesliga', sport: 'FOOTBALL' },
  { code: 'SA', name: 'Serie A', sport: 'FOOTBALL' },
  { code: 'FL1', name: 'Ligue 1', sport: 'FOOTBALL' },
  { code: 'NBA', name: 'NBA', sport: 'BASKETBALL' },
  { code: 'NHL', name: 'NHL', sport: 'HOCKEY' },
  { code: 'ATP', name: 'ATP Tour', sport: 'TENNIS' },
  { code: 'WTA', name: 'WTA Tour', sport: 'TENNIS' },
];

export const SPORTS_TREE: SportTreeItem[] = [
  {
    code: 'FOOTBALL',
    label: 'Piłka nożna',
    icon: Volleyball,
    leagues: [
      { code: 'PL', name: 'Premier League', sport: 'FOOTBALL' },
      { code: 'PD', name: 'La Liga', sport: 'FOOTBALL' },
      { code: 'BL1', name: 'Bundesliga', sport: 'FOOTBALL' },
      { code: 'SA', name: 'Serie A', sport: 'FOOTBALL' },
      { code: 'FL1', name: 'Ligue 1', sport: 'FOOTBALL' },
    ],
  },
  {
    code: 'BASKETBALL',
    label: 'Koszykówka',
    icon: Dribbble,
    leagues: [
      { code: 'NBA', name: 'NBA', sport: 'BASKETBALL' },
      { code: 'EUROLEAGUE', name: 'Euroliga', sport: 'BASKETBALL' },
    ],
  },
  {
    code: 'TENNIS',
    label: 'Tenis ziemny',
    icon: Trophy,
    leagues: [
      { code: 'ATP', name: 'ATP Tour', sport: 'TENNIS' },
      { code: 'WTA', name: 'WTA Tour', sport: 'TENNIS' },
    ],
  },
  {
    code: 'CS2',
    label: 'Counter-Strike 2',
    icon: Crosshair,
    leagues: [],
  },
  {
    code: 'HOCKEY',
    label: 'Hokej na lodzie',
    icon: Snowflake,
    leagues: [{ code: 'NHL', name: 'NHL', sport: 'HOCKEY' }],
  },
];
