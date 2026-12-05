import { useMemo, useState } from 'react';
import { Minus, Plus } from 'lucide-react';
import { Card, ScreenHeader } from '@/components/ui';
import { projectionDefaults, projectBalance } from '@/data';

function Slider({
  label,
  value,
  display,
  min,
  max,
  step,
  onChange,
}: {
  label: string;
  value: number;
  display: string;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
}) {
  return (
    <div>
      <div className="flex items-baseline justify-between mb-1.5">
        <span className="text-[13px] text-ink-soft">{label}</span>
        <span className="text-[14px] font-semibold text-ink">{display}</span>
      </div>
      <div className="relative flex items-center">
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          onChange={(e) => onChange(Number(e.target.value))}
          className="w-full appearance-none bg-transparent [&::-webkit-slider-runnable-track]:h-1.5 [&::-webkit-slider-runnable-track]:rounded-full [&::-webkit-slider-runnable-track]:bg-sage-100 [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:w-5 [&::-webkit-slider-thumb]:h-5 [&::-webkit-slider-thumb]:-mt-[7px] [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-ink [&::-webkit-slider-thumb]:shadow-sm"
        />
      </div>
      <div className="flex justify-between mt-2">
        <button
          onClick={() => onChange(Math.max(min, value - step))}
          className="w-7 h-7 rounded-full border border-line flex items-center justify-center active:bg-canvas"
        >
          <Minus size={12} className="text-ink-soft" />
        </button>
        <button
          onClick={() => onChange(Math.min(max, value + step))}
          className="w-7 h-7 rounded-full border border-line flex items-center justify-center active:bg-canvas"
        >
          <Plus size={12} className="text-ink-soft" />
        </button>
      </div>
    </div>
  );
}

export function ProjectionScreen() {
  const [monthlySavings, setMonthlySavings] = useState(projectionDefaults.monthlySavings);
  const [salaryIncrease, setSalaryIncrease] = useState(projectionDefaults.salaryIncrease);
  const [investmentRate, setInvestmentRate] = useState(projectionDefaults.investmentReturn);

  const series = useMemo(() => {
    const pts: { year: number; value: number }[] = [];
    for (let y = 0; y <= 10; y++) {
      pts.push({
        year: y,
        value: projectBalance(projectionDefaults.startingBalance, monthlySavings, salaryIncrease, investmentRate, y),
      });
    }
    return pts;
  }, [monthlySavings, salaryIncrease, investmentRate]);

  const y10 = series[10].value;
  const y5 = series[5].value;
  const y1 = series[1].value;

  const chartW = 300;
  const chartH = 120;
  const maxVal = y10 * 1.02;
  const toXY = (v: number, y: number) => {
    const x = (y / 10) * chartW;
    const val = Math.min(v, maxVal);
    return [x, chartH - (val / maxVal) * chartH];
  };
  const linePath = series.map((p, i) => {
    const [x, yv] = toXY(p.value, p.year);
    return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${yv.toFixed(1)}`;
  }).join(' ');
  const areaPath = `${linePath} L${chartW},${chartH} L0,${chartH} Z`;

  const milestones = [1, 5, 10];

  return (
    <div className="pb-28">
      <ScreenHeader title="Future Projection" subtitle="Adjust the levers to see how your future changes" />

      <div className="px-5">
        <Card className="p-5 animate-fadeUp">
          <div className="flex items-center justify-between">
            <p className="text-[13px] text-ink-mute">Projected in 10 years</p>
            <span className="text-[12px] font-medium text-ink-faint">Starting from ${projectionDefaults.startingBalance.toLocaleString()}</span>
          </div>
          <p className="mt-1 text-[36px] font-semibold tracking-tight text-ink">
            ${Math.round(y10).toLocaleString()}
          </p>

          <svg viewBox={`0 0 ${chartW} ${chartH + 8}`} className="w-full mt-3" role="img" aria-label="Projected balance over 10 years">
            <defs>
              <linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#5F8A62" stopOpacity="0.16" />
                <stop offset="100%" stopColor="#5F8A62" stopOpacity="0" />
              </linearGradient>
            </defs>
            {[0.25, 0.5, 0.75].map((f) => (
              <line key={f} x1="0" x2={chartW} y1={chartH * f} y2={chartH * f} stroke="#EAE6DE" strokeWidth="1" />
            ))}
            <path d={areaPath} fill="url(#fill)" />
            <path d={linePath} fill="none" stroke="#4C7150" strokeWidth="2.5" strokeLinecap="round" />
            {milestones.map((m) => {
              const [x, yv] = toXY(series[m].value, m);
              return <circle key={m} cx={x} cy={yv} r="3.5" fill="#FFFFFF" stroke="#4C7150" strokeWidth="2" />;
            })}
          </svg>
          <div className="flex justify-between text-[11px] text-ink-faint px-1">
            <span>Today</span>
            <span>Yr 5</span>
            <span>Yr 10</span>
          </div>

          <div className="mt-5 border-t border-line pt-4">
            <p className="text-[12px] font-medium text-ink-mute mb-3">Year-by-year forecast</p>
            <div className="projection-columns h-[92px] flex items-end gap-2" role="img" aria-label="Column chart of projected account balance">
              {[0, 2, 4, 6, 8, 10].map((year) => {
                const value = series[year].value;
                const height = Math.max(8, (value / y10) * 82);
                return (
                  <div key={year} className="flex-1 h-full flex flex-col justify-end items-center gap-1">
                    <div
                      className="w-full max-w-[24px] rounded-t-md bg-sage-500 transition-all duration-500"
                      style={{ height: `${height}px` }}
                      title={`Year ${year}: $${Math.round(value).toLocaleString()}`}
                    />
                    <span className="chart-label text-[9px] text-ink-faint">Y{year}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </Card>
      </div>

      <div className="px-5 mt-4">
        <Card className="divide-y divide-line overflow-hidden animate-fadeUp">
          {milestones.map((m) => (
            <div key={m} className="flex items-center justify-between px-4 py-3.5">
              <p className="text-[14px] text-ink-soft">{m} year{m > 1 ? 's' : ''}</p>
              <p className="text-[16px] font-semibold text-ink">${Math.round(m === 1 ? y1 : m === 5 ? y5 : y10).toLocaleString()}</p>
            </div>
          ))}
        </Card>
      </div>

      <div className="px-5 mt-5">
        <Card className="p-5 space-y-6 animate-fadeUp">
          <Slider
            label="Monthly savings"
            value={monthlySavings}
            display={`$${monthlySavings.toLocaleString()}`}
            min={0}
            max={4000}
            step={50}
            onChange={setMonthlySavings}
          />
          <Slider
            label="Expected salary increase"
            value={salaryIncrease}
            display={`${salaryIncrease.toFixed(1)}% / yr`}
            min={0}
            max={10}
            step={0.5}
            onChange={setSalaryIncrease}
          />
          <Slider
            label="Investment return rate"
            value={investmentRate}
            display={`${investmentRate.toFixed(1)}% / yr`}
            min={0}
            max={12}
            step={0.5}
            onChange={setInvestmentRate}
          />
          <p className="text-[12px] text-ink-mute leading-relaxed border-t border-line pt-4">
            Projections assume consistent contributions and reinvested returns. Past performance doesn't
            guarantee future results. This is an estimate, not financial advice.
          </p>
        </Card>
      </div>
    </div>
  );
}
