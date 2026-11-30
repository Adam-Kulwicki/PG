import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatCurrency } from '../../utils/decimal';

export interface EquitySeriesMeta {
  dataKey: string;
  label: string;
  color: string;
}

export interface EquityChartPoint {
  label: string;
  [seriesKey: string]: string | number | null | undefined;
}

export function EquityCurveChart({
  data,
  series,
  height = 280,
}: {
  data: EquityChartPoint[];
  series: EquitySeriesMeta[];
  height?: number;
}) {
  if (data.length === 0 || series.length === 0) {
    return (
      <div
        style={{ height }}
        className="flex items-center justify-center rounded-xl border border-dashed border-muted/30 bg-canvas-deep/50 text-xs text-text-secondary"
      >
        Brak rozliczonych kuponów do wyrysowania krzywej kapitału.
      </div>
    );
  }

  return (
    <div style={{ width: '100%', height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 10, right: 16, left: 6, bottom: 4 }}>
          <CartesianGrid stroke="rgba(148, 137, 121, 0.18)" strokeDasharray="3 3" />
          <XAxis
            dataKey="label"
            stroke="#948979"
            tick={{ fill: '#B8AA96', fontSize: 11 }}
            tickLine={false}
          />
          <YAxis
            stroke="#948979"
            tick={{ fill: '#B8AA96', fontSize: 11 }}
            tickLine={false}
            domain={['auto', 'auto']}
            width={72}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#222831',
              borderColor: 'rgba(223, 208, 184, 0.35)',
              borderRadius: '12px',
              color: '#DFD0B8',
              fontSize: '12px',
            }}
            formatter={(value) => [
              typeof value === 'number' ? formatCurrency(value) : String(value),
              '',
            ]}
          />
          {series.length > 1 && (
            <Legend
              wrapperStyle={{ fontSize: '12px', color: '#DFD0B8' }}
            />
          )}
          {series.map((line) => (
            <Line
              key={line.dataKey}
              type="monotone"
              dataKey={line.dataKey}
              name={line.label}
              stroke={line.color}
              strokeWidth={2.2}
              dot={data.length <= 24 ? { r: 2.5 } : false}
              activeDot={{ r: 5 }}
              connectNulls
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
