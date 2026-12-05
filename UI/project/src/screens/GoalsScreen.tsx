import { useState } from 'react';
import { Plus, CalendarDays } from 'lucide-react';
import { Card, ScreenHeader, Progress } from '@/components/ui';
import { goals } from '@/data';
import type { Goal } from '@/data';

const toneStyles: Record<Goal['accent'], { bar: 'sage' | 'clay' | 'ink'; chip: string }> = {
  sage: { bar: 'sage', chip: 'text-sage-700 bg-sage-100' },
  ink: { bar: 'ink', chip: 'text-ink bg-sage-50' },
  clay: { bar: 'clay', chip: 'text-clay-700 bg-clay-100' },
};

function etaDate(months: number): string {
  const d = new Date();
  d.setMonth(d.getMonth() + months);
  return d.toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
}

export function GoalsScreen() {
  const [boosted, setBoosted] = useState<string[]>([]);
  const totalSaved = goals.reduce((s, g) => s + g.saved, 0);
  const totalTarget = goals.reduce((s, g) => s + g.target, 0);

  return (
    <div className="pb-28">
      <ScreenHeader title="Goals" subtitle={`${totalSaved.toLocaleString()} saved toward ${totalTarget.toLocaleString()}`} />

      <div className="px-5">
        <Card className="p-5 animate-fadeUp">
          <div className="flex items-baseline justify-between mb-3">
            <p className="text-[13px] text-ink-mute">All goals combined</p>
            <p className="text-[13px] font-medium text-ink-soft">{Math.round((totalSaved / totalTarget) * 100)}%</p>
          </div>
          <Progress value={totalSaved} max={totalTarget} height="h-2" />
          <div className="mt-4 flex gap-2">
            <div className="flex-1 rounded-xl bg-canvas p-3">
              <p className="text-[11px] text-ink-mute">Monthly in</p>
              <p className="text-[15px] font-semibold text-ink">
                ${goals.reduce((s, g) => s + g.monthlyContribution, 0).toLocaleString()}
              </p>
            </div>
            <div className="flex-1 rounded-xl bg-canvas p-3">
              <p className="text-[11px] text-ink-mute">Suggested</p>
              <p className="text-[15px] font-semibold text-sage-600">
                ${goals.reduce((s, g) => s + g.suggestedMonthly, 0).toLocaleString()}
              </p>
            </div>
          </div>
        </Card>
      </div>

      <div className="px-5 mt-4 space-y-4">
        {goals.map((g) => {
          const pct = Math.round((g.saved / g.target) * 100);
          const styles = toneStyles[g.accent];
          const extra = boosted.includes(g.id) ? 100 : 0;
          const effSaved = g.saved + extra;
          const effPct = Math.round((effSaved / g.target) * 100);
          return (
            <Card key={g.id} className="p-5 animate-fadeUp">
              <div className="flex items-start justify-between">
                <div>
                  <h2 className="text-[17px] font-semibold text-ink">{g.name}</h2>
                  <p className="text-[13px] text-ink-mute mt-0.5">
                    ${effSaved.toLocaleString()} of ${g.target.toLocaleString()}
                  </p>
                </div>
                <span className="text-[13px] font-semibold text-ink-soft">{effPct}%</span>
              </div>

              <div className="mt-3.5">
                <Progress value={effSaved} max={g.target} tone={styles.bar} height="h-2" />
              </div>

              <div className="mt-4 grid grid-cols-2 gap-2">
                <div className="rounded-xl bg-canvas px-3 py-2.5">
                  <p className="text-[11px] text-ink-mute flex items-center gap-1">
                    <CalendarDays size={11} /> Estimated finish
                  </p>
                  <p className="text-[14px] font-semibold text-ink mt-0.5">{etaDate(g.etaMonths)}</p>
                </div>
                <div className="rounded-xl bg-canvas px-3 py-2.5">
                  <p className="text-[11px] text-ink-mute">Suggested monthly</p>
                  <p className="text-[14px] font-semibold text-sage-600 mt-0.5">${g.suggestedMonthly}</p>
                </div>
              </div>

              {extra === 0 ? (
                <button
                  onClick={() => setBoosted([...boosted, g.id])}
                  className="mt-4 w-full flex items-center justify-center gap-1.5 rounded-xl border border-line py-2.5 text-[14px] font-semibold text-ink active:bg-canvas transition-colors"
                >
                  <Plus size={15} /> Add $100 from safe-to-spend
                </button>
              ) : (
                <p className="mt-4 text-center text-[13px] font-medium text-sage-600">
                  Added — finishing around {etaDate(Math.max(1, Math.round(((g.target - effSaved) / g.monthlyContribution))))}
                </p>
              )}
            </Card>
          );
        })}
      </div>
    </div>
  );
}
