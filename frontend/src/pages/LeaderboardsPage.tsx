import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Bot, Crown, ExternalLink, RefreshCw, Shield, Users } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  Button,
  Card,
  EmptyState,
  LoadingState,
} from '../components/ui/Primitives';
import { useAuth } from '../context/AuthContext';
import {
  useAgentsLeaderboard,
  useUsersLeaderboard,
} from '../hooks/useBackendQueries';
import {
  formatCurrency,
  formatRoi,
  formatSignedCurrency,
} from '../utils/decimal';

type LeaderboardTab = 'users' | 'agents';

export function LeaderboardsPage() {
  const [activeTab, setActiveTab] = useState<LeaderboardTab>('users');
  const { user, isAdmin } = useAuth();

  const {
    data: usersRanking,
    isLoading: isUsersLoading,
    refetch: refetchUsers,
  } = useUsersLeaderboard();
  const {
    data: agentsRanking,
    isLoading: isAgentsLoading,
    refetch: refetchAgents,
  } = useAgentsLeaderboard();

  const isLoading = activeTab === 'users' ? isUsersLoading : isAgentsLoading;

  const currentItems =
    activeTab === 'users'
      ? (usersRanking ?? []).map((u) => ({
          id: u.id,
          name: u.username,
          subtitle: null as string | null,
          initialBankroll: u.initialBankroll,
          currentBankroll: u.currentBankroll,
          totalProfit: u.totalProfit,
          roiPct: u.roiPct,
          totalBets: u.totalBets,
          wonBets: u.wonBets,
        }))
      : (agentsRanking ?? []).map((a) => ({
          id: a.id,
          name: a.name,
          subtitle: a.strategyDescription,
          initialBankroll: a.initialBankroll,
          currentBankroll: a.currentBankroll,
          totalProfit: a.totalProfit,
          roiPct: a.roiPct,
          totalBets: a.totalBets,
          wonBets: a.wonBets,
        }));

  const topThree = currentItems.slice(0, 3);
  const chartData = currentItems.slice(0, 10).map((row) => ({
    name: row.name.length > 14 ? `${row.name.slice(0, 13)}…` : row.name,
    roiPct: row.roiPct,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-accent sm:text-3xl">
            Rankingi skuteczności
          </h1>
          <p className="mt-1 text-sm text-text-secondary">
            Osobne tabele wyników dla aktywnych ludzkich typerów oraz autonomicznych agentów AI.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex rounded-xl bg-surface p-1 panel-border">
            <button
              type="button"
              onClick={() => setActiveTab('users')}
              className={`inline-flex cursor-pointer items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                activeTab === 'users'
                  ? 'brand-cta font-bold'
                  : 'text-text-secondary hover:text-accent'
              }`}
            >
              <Users className="h-4 w-4" />
              Typerzy ({usersRanking?.length ?? 0})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('agents')}
              className={`inline-flex cursor-pointer items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                activeTab === 'agents'
                  ? 'brand-cta font-bold'
                  : 'text-text-secondary hover:text-accent'
              }`}
            >
              <Bot className="h-4 w-4" />
              Agenci AI ({agentsRanking?.length ?? 0})
            </button>
          </div>

          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              void refetchUsers();
              void refetchAgents();
            }}
          >
            <RefreshCw className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {isLoading ? (
        <LoadingState label="Ładowanie rankingu..." />
      ) : currentItems.length === 0 ? (
        <EmptyState
          title={
            activeTab === 'users'
              ? 'Brak zarejestrowanych typerów'
              : 'Brak zarejestrowanych agentów AI'
          }
          description={
            activeTab === 'users'
              ? 'Zarejestruj pierwsze konto typera, aby pojawić się w rankingu.'
              : 'Brak zarejestrowanych agentów AI w rankingu.'
          }
        />
      ) : (
        <>
          {/* Podium TOP 3 */}
          <div className="grid gap-4 md:grid-cols-3">
            {topThree.map((entry, idx) => {
              const rank = idx + 1;
              const topStripe =
                rank === 1
                  ? 'bg-brand-gold'
                  : rank === 2
                    ? 'bg-brand-orange'
                    : 'bg-brand-terracotta';
              const ringStyle =
                rank === 1
                  ? 'border-brand-gold/65 bg-surface-elevated'
                  : rank === 2
                    ? 'border-brand-orange/50 bg-surface/95'
                    : 'border-brand-terracotta/45 bg-surface/85';
              const winRate =
                entry.totalBets > 0
                  ? (entry.wonBets / entry.totalBets) * 100
                  : 0;

              return (
                <Card key={entry.id} className={`overflow-hidden p-0 ${ringStyle}`}>
                  <div className={`h-1 w-full ${topStripe}`} />
                  <div className="p-5">
                  <div className="flex items-start justify-between gap-2">
                    <span className="font-numeric inline-flex items-center gap-1.5 rounded-full border border-brand-grape/70 bg-canvas-deep px-2.5 py-1 text-xs font-bold text-accent">
                      <Crown
                        className={`h-3.5 w-3.5 ${
                          rank === 1
                            ? 'text-brand-gold'
                            : rank === 2
                              ? 'text-brand-orange'
                              : 'text-brand-terracotta'
                        }`}
                      />
                      #{rank}
                    </span>
                    <span
                      className={`font-numeric text-sm font-bold ${
                        entry.roiPct > 0
                          ? 'text-positive'
                          : entry.roiPct < 0
                            ? 'text-negative'
                            : 'text-text-secondary'
                      }`}
                    >
                      {formatRoi(entry.roiPct)}
                    </span>
                  </div>

                  <h2 className="font-display mt-3 truncate text-lg font-bold text-accent">
                    {entry.name}
                  </h2>
                  {entry.subtitle && (
                    <p className="mt-0.5 line-clamp-2 text-xs text-text-secondary">
                      {entry.subtitle}
                    </p>
                  )}

                  <div className="mt-4 flex items-baseline justify-between border-t border-muted/20 pt-3">
                    <div>
                      <span className="block text-[10px] text-muted uppercase">
                        Saldo
                      </span>
                      <span className="font-numeric text-base font-bold text-accent">
                        {formatCurrency(entry.currentBankroll)}
                      </span>
                    </div>
                    <div className="text-right">
                      <span className="block text-[10px] text-muted uppercase">
                        Trafienia
                      </span>
                      <span className="font-numeric text-xs text-text-secondary">
                        {entry.wonBets}/{entry.totalBets} ({winRate.toFixed(0)}%)
                      </span>
                    </div>
                  </div>
                  </div>
                </Card>
              );
            })}
          </div>

          {/* Wykres słupkowy ROI */}
          {chartData.length > 0 && (
            <Card className="p-5">
              <h2 className="font-display mb-3 text-sm font-semibold text-muted uppercase">
                Porównanie ROI % (Top {chartData.length})
              </h2>
              <div className="h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                    <CartesianGrid stroke="rgba(147,136,186,0.22)" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="name"
                      stroke="#9388BA"
                      tick={{ fill: '#CEC7E3', fontSize: 11 }}
                      tickLine={false}
                    />
                    <YAxis
                      stroke="#9388BA"
                      tick={{ fill: '#CEC7E3', fontSize: 11 }}
                      tickLine={false}
                      unit="%"
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#1F2041',
                        borderColor: 'rgba(240, 162, 2, 0.5)',
                        borderRadius: '12px',
                        color: '#FAF6EE',
                        fontSize: '12px',
                      }}
                      formatter={(val) => [`${Number(val).toFixed(2)}%`, 'ROI']}
                    />
                    <Bar dataKey="roiPct" radius={[6, 6, 0, 0]}>
                      {chartData.map((item, index) => (
                        <Cell
                          key={index}
                          fill={
                            item.roiPct > 0
                              ? '#F0A202'
                              : item.roiPct < 0
                                ? '#D95D39'
                                : '#4B3F72'
                          }
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          )}

          {/* Pełna tabela */}
          <Card className="p-5">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-muted/25 text-xs text-muted">
                    <th className="py-2.5 pr-3 font-medium">#</th>
                    <th className="px-3 py-2.5 font-medium">
                      {activeTab === 'users' ? 'Typer' : 'Agent AI'}
                    </th>
                    <th className="font-numeric px-3 py-2.5 text-right font-medium">
                      Start
                    </th>
                    <th className="font-numeric px-3 py-2.5 text-right font-medium">
                      Saldo
                    </th>
                    <th className="font-numeric px-3 py-2.5 text-right font-medium">
                      Zysk netto
                    </th>
                    <th className="font-numeric px-3 py-2.5 text-right font-medium">
                      ROI %
                    </th>
                    <th className="font-numeric px-3 py-2.5 text-right font-medium">
                      Wygrane / Kupony
                    </th>
                    <th className="pl-3 py-2.5 text-right font-medium">Akcje</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-muted/15">
                  {currentItems.map((entry, idx) => {
                    const isMe = activeTab === 'users' && user?.id === entry.id;
                    const winRate =
                      entry.totalBets > 0
                        ? (entry.wonBets / entry.totalBets) * 100
                        : 0;
                    return (
                      <tr
                        key={entry.id}
                        className={
                          isMe ? 'bg-brand-gold/12' : 'hover:bg-canvas-deep/40'
                        }
                      >
                        <td className="font-numeric py-3 pr-3 font-bold text-muted">
                          {idx + 1}
                        </td>
                        <td className="px-3 py-3">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-accent">
                              {entry.name}
                            </span>
                            {isMe && (
                              <span className="brand-cta rounded px-1.5 py-0.5 text-[10px] font-bold">
                                TY
                              </span>
                            )}
                          </div>
                          {entry.subtitle && (
                            <p className="mt-0.5 max-w-md truncate text-xs text-text-secondary">
                              {entry.subtitle}
                            </p>
                          )}
                        </td>
                        <td className="font-numeric px-3 py-3 text-right text-text-secondary">
                          {formatCurrency(entry.initialBankroll)}
                        </td>
                        <td className="font-numeric px-3 py-3 text-right font-bold text-accent">
                          {formatCurrency(entry.currentBankroll)}
                        </td>
                        <td
                          className={`font-numeric px-3 py-3 text-right font-semibold ${
                            entry.totalProfit > 0
                              ? 'text-positive'
                              : entry.totalProfit < 0
                                ? 'text-negative'
                                : 'text-text-secondary'
                          }`}
                        >
                          {formatSignedCurrency(entry.totalProfit)}
                        </td>
                        <td
                          className={`font-numeric px-3 py-3 text-right font-semibold ${
                            entry.roiPct > 0
                              ? 'text-positive'
                              : entry.roiPct < 0
                                ? 'text-negative'
                                : 'text-text-secondary'
                          }`}
                        >
                          {formatRoi(entry.roiPct)}
                        </td>
                        <td className="font-numeric px-3 py-3 text-right text-text-secondary">
                          {entry.wonBets} / {entry.totalBets}{' '}
                          <span className="text-xs text-muted">
                            ({winRate.toFixed(0)}%)
                          </span>
                        </td>
                        <td className="pl-3 py-3 text-right">
                          {activeTab === 'agents' ? (
                            <Link
                              to={`/agents/${entry.id}`}
                              className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline"
                            >
                              Kupony
                              <ExternalLink className="h-3.5 w-3.5" />
                            </Link>
                          ) : isAdmin ? (
                            <Link
                              to={`/admin?tab=system&userId=${entry.id}`}
                              className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline"
                            >
                              <Shield className="h-3.5 w-3.5" />
                              Inspektor
                            </Link>
                          ) : (
                            <span className="text-xs text-muted">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
