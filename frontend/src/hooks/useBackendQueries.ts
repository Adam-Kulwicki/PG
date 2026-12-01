/**
 * Hooki TanStack Query spięte z warstwą serwisów API B.A.N.K.R.U.T.
 */

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import {
  agentsApi,
  healthApi,
  ingestApi,
  matchesApi,
  predictionsApi,
  simulationApi,
  usersApi,
  type CreateAgentPayload,
  type CreatePredictionPayload,
  type IngestSportTarget,
  type MatchesQueryFilter,
  type PlaceUserBetPayload,
  type StartBacktestPayload,
  type UserBetsFilter,
} from '../api/services';
import { useAuth } from '../context/AuthContext';

const HEALTH_POLL_INTERVAL_MS = 30_000;
const RUNNING_BACKTEST_POLL_INTERVAL_MS = 1200;
const MATCH_CACHE_STALE_MS = 5 * 60_000;

export function useHealth(enabled = true) {
  return useQuery({
    queryKey: ['health'],
    queryFn: () => healthApi.getHealth(),
    enabled,
    refetchInterval: HEALTH_POLL_INTERVAL_MS,
    retry: 1,
  });
}

export function useMatches(filter: MatchesQueryFilter) {
  return useQuery({
    queryKey: ['matches', filter],
    queryFn: () => matchesApi.listMatches(filter),
    staleTime: 20_000,
    placeholderData: keepPreviousData,
  });
}

export function useMatchDetail(matchId: number | null) {
  return useQuery({
    queryKey: ['match', matchId],
    queryFn: () => matchesApi.getMatchById(matchId as number),
    enabled: matchId !== null && Number.isFinite(matchId) && matchId > 0,
    staleTime: MATCH_CACHE_STALE_MS,
  });
}

export function useMyBets(filter: UserBetsFilter = {}, enabled = true) {
  const { isAuthenticated } = useAuth();
  return useQuery({
    queryKey: ['myBets', filter],
    queryFn: () => usersApi.getMyBets(filter),
    enabled: isAuthenticated && enabled,
    staleTime: 15_000,
  });
}

export function usePlaceUserBet() {
  const queryClient = useQueryClient();
  const { updateLocalBankroll } = useAuth();

  return useMutation({
    mutationFn: (payload: PlaceUserBetPayload) => usersApi.placeMyBet(payload),
    onSuccess: (result) => {
      updateLocalBankroll(result.newBankroll);
      void queryClient.invalidateQueries({ queryKey: ['myBets'] });
      void queryClient.invalidateQueries({ queryKey: ['usersLeaderboard'] });
    },
  });
}

export function useAdminUserBets(
  userId: number | null,
  filter: UserBetsFilter = {}
) {
  const { isAdmin } = useAuth();
  return useQuery({
    queryKey: ['adminUserBets', userId, filter],
    queryFn: () => usersApi.getUserBetsById(userId as number, filter),
    enabled: isAdmin && userId !== null && userId > 0,
    retry: false,
  });
}

export function useUsersLeaderboard() {
  return useQuery({
    queryKey: ['usersLeaderboard'],
    queryFn: () => usersApi.getLeaderboard(),
    staleTime: 20_000,
  });
}

export function useAgentsLeaderboard() {
  return useQuery({
    queryKey: ['agentsLeaderboard'],
    queryFn: () => agentsApi.getLeaderboard(),
    staleTime: 20_000,
  });
}

export function useAgents() {
  return useQuery({
    queryKey: ['agents'],
    queryFn: () => agentsApi.listAgents(),
    staleTime: 20_000,
  });
}

export function useRegisterAgent() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateAgentPayload) => agentsApi.registerAgent(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['agents'] });
      void queryClient.invalidateQueries({ queryKey: ['agentsLeaderboard'] });
    },
  });
}

export function useAgentBets(agentId: number | null) {
  return useQuery({
    queryKey: ['agentBets', agentId],
    queryFn: () => agentsApi.getAgentBets(agentId as number),
    enabled: agentId !== null && agentId > 0,
    staleTime: 15_000,
  });
}

export function useCreatePrediction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreatePredictionPayload) =>
      predictionsApi.createPrediction(payload),
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ['matches'] });
      void queryClient.invalidateQueries({ queryKey: ['match', created.matchId] });
    },
  });
}

export function useTriggerIngest() {
  return useMutation({
    mutationFn: ({
      sport,
      includeHistory,
    }: {
      sport: IngestSportTarget;
      includeHistory: boolean;
    }) => ingestApi.triggerIngest(sport, includeHistory),
  });
}

export function useSettleSimulation() {
  const queryClient = useQueryClient();
  const { refreshProfile } = useAuth();
  return useMutation({
    mutationFn: () => simulationApi.settle(),
    onSuccess: () => {
      void refreshProfile();
      void queryClient.invalidateQueries({ queryKey: ['myBets'] });
      void queryClient.invalidateQueries({ queryKey: ['usersLeaderboard'] });
      void queryClient.invalidateQueries({ queryKey: ['agentsLeaderboard'] });
      void queryClient.invalidateQueries({ queryKey: ['agents'] });
      void queryClient.invalidateQueries({ queryKey: ['agentBets'] });
    },
  });
}

export function useBacktestRuns() {
  return useQuery({
    queryKey: ['backtestRuns'],
    queryFn: () => simulationApi.listBacktestRuns(),
    refetchInterval: (query) => {
      const runs = query.state.data;
      const hasRunning = runs?.some((run) => run.status === 'RUNNING');
      return hasRunning ? RUNNING_BACKTEST_POLL_INTERVAL_MS : 10_000;
    },
  });
}

export function useLatestBacktest(enabled = true) {
  return useQuery({
    queryKey: ['backtestLatest'],
    queryFn: () => simulationApi.getLatestBacktest(),
    enabled,
    retry: false,
  });
}

export function useBacktestRun(runId: number | null) {
  return useQuery({
    queryKey: ['backtestRun', runId],
    queryFn: () => simulationApi.getBacktestRun(runId as number),
    enabled: runId !== null && runId > 0,
    retry: false,
    refetchInterval: (query) =>
      query.state.data?.status === 'RUNNING'
        ? RUNNING_BACKTEST_POLL_INTERVAL_MS
        : false,
  });
}

export function useBacktestLeaderboard(runId: number | null, isRunning: boolean) {
  return useQuery({
    queryKey: ['backtestLeaderboard', runId],
    queryFn: () => simulationApi.getBacktestLeaderboard(runId as number),
    enabled: runId !== null && runId > 0,
    retry: false,
    refetchInterval: isRunning ? RUNNING_BACKTEST_POLL_INTERVAL_MS : false,
  });
}

export function useBacktestBets(
  runId: number | null,
  agentId: number | undefined,
  isRunning: boolean
) {
  return useQuery({
    queryKey: ['backtestBets', runId, agentId ?? 'all'],
    queryFn: () => simulationApi.getBacktestBets(runId as number, agentId),
    enabled: runId !== null && runId > 0,
    retry: false,
    refetchInterval: isRunning ? RUNNING_BACKTEST_POLL_INTERVAL_MS : false,
  });
}

export function useStartBacktest() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: StartBacktestPayload) =>
      simulationApi.startBacktest(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['backtestRuns'] });
      void queryClient.invalidateQueries({ queryKey: ['backtestLatest'] });
    },
  });
}
