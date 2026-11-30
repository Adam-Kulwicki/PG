import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import type { BetSelection, MatchItem } from '../domain/types';

export interface BetSlipDraft {
  match: MatchItem;
  selection: BetSelection;
  odds: number;
}

interface BetSlipContextValue {
  draft: BetSlipDraft | null;
  stakeInput: string;
  noteInput: string;
  isMobileDrawerOpen: boolean;
  selectOutcome: (match: MatchItem, selection: BetSelection, odds: number) => void;
  clearSlip: () => void;
  setStakeInput: (value: string) => void;
  setNoteInput: (value: string) => void;
  setMobileDrawerOpen: (isOpen: boolean) => void;
}

const BetSlipContext = createContext<BetSlipContextValue | null>(null);

const DEFAULT_STAKE_INPUT = '50.00';

export function BetSlipProvider({ children }: { children: ReactNode }) {
  const [draft, setDraft] = useState<BetSlipDraft | null>(null);
  const [stakeInput, setStakeInput] = useState<string>(DEFAULT_STAKE_INPUT);
  const [noteInput, setNoteInput] = useState<string>('');
  const [isMobileDrawerOpen, setMobileDrawerOpen] = useState<boolean>(false);

  const selectOutcome = useCallback(
    (match: MatchItem, selection: BetSelection, odds: number) => {
      setDraft((prev) => {
        // Kliknięcie tego samego kursu odznacza kupon (wygodne na liście meczów).
        if (
          prev &&
          prev.match.id === match.id &&
          prev.selection === selection
        ) {
          return null;
        }
        return { match, selection, odds };
      });
    },
    []
  );

  const clearSlip = useCallback(() => {
    setDraft(null);
    setNoteInput('');
    setMobileDrawerOpen(false);
  }, []);

  const value = useMemo<BetSlipContextValue>(
    () => ({
      draft,
      stakeInput,
      noteInput,
      isMobileDrawerOpen,
      selectOutcome,
      clearSlip,
      setStakeInput,
      setNoteInput,
      setMobileDrawerOpen,
    }),
    [
      draft,
      stakeInput,
      noteInput,
      isMobileDrawerOpen,
      selectOutcome,
      clearSlip,
    ]
  );

  return (
    <BetSlipContext.Provider value={value}>{children}</BetSlipContext.Provider>
  );
}

export function useBetSlip(): BetSlipContextValue {
  const ctx = useContext(BetSlipContext);
  if (!ctx) {
    throw new Error('useBetSlip musi być wywołane wewnątrz BetSlipProvider');
  }
  return ctx;
}
