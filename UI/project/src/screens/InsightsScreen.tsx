import { useState } from 'react';
import { ArrowRight, Check, Info } from 'lucide-react';
import { Card, ScreenHeader, Badge } from '@/components/ui';
import { insights } from '@/data';

const toneBadge: Record<string, { tone: 'positive' | 'neutral' | 'warning'; label: string }> = {
  positive: { tone: 'positive', label: 'Working well' },
  neutral: { tone: 'neutral', label: 'Pattern noticed' },
  warning: { tone: 'warning', label: 'Worth attention' },
};

export function InsightsScreen() {
  const [applied, setApplied] = useState<string[]>([]);

  const totalImpact = insights.reduce((s, i) => s + i.annualImpact, 0);

  return (
    <div className="pb-28">
      <ScreenHeader title="Insights" subtitle="Observations from your last 90 days" />

      <div className="px-5">
        <Card className="p-4">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[13px] text-ink-mute">Combined opportunity</p>
              <p className="text-[24px] font-semibold tracking-tight text-ink mt-0.5">
                ${totalImpact.toLocaleString()}<span className="text-[14px] font-normal text-ink-mute"> / year</span>
              </p>
            </div>
            <Badge tone="positive">{insights.length} insights</Badge>
          </div>
        </Card>
      </div>

      <div className="px-5 mt-4 space-y-4">
        {insights.map((i) => {
          const isApplied = applied.includes(i.id);
          const meta = toneBadge[i.tone];
          return (
            <Card key={i.id} className="p-5 animate-fadeUp">
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-[16px] font-semibold leading-snug text-ink">{i.title}</h2>
                <Badge tone={meta.tone}>{meta.label}</Badge>
              </div>

              <div className="mt-3 flex items-start gap-2">
                <Info size={14} className="text-ink-faint mt-0.5 shrink-0" />
                <p className="text-[13px] text-ink-soft leading-relaxed">{i.explanation}</p>
              </div>

              <div className="mt-4 rounded-xl bg-canvas p-3.5">
                <div className="flex items-center justify-between">
                  <p className="text-[12px] text-ink-mute">Estimated annual impact</p>
                  <p className="text-[16px] font-semibold text-sage-600">${i.annualImpact.toLocaleString()}</p>
                </div>
              </div>

              <div className="mt-4 border-t border-line pt-4">
                <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-ink-mute">Recommended action</p>
                <p className="text-[13px] text-ink mt-1.5 leading-relaxed">{i.action}</p>
                <button
                  onClick={() => !isApplied && setApplied([...applied, i.id])}
                  className={`mt-3.5 w-full flex items-center justify-center gap-2 rounded-xl py-2.5 text-[14px] font-semibold transition-colors ${
                    isApplied ? 'bg-sage-100 text-sage-700' : 'bg-ink text-canvas active:bg-sage-800'
                  }`}
                >
                  {isApplied ? (
                    <>
                      <Check size={16} /> Applied to your plan
                    </>
                  ) : (
                    <>
                      Take this action <ArrowRight size={15} />
                    </>
                  )}
                </button>
              </div>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
