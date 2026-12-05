import { useState } from 'react';
import { AlertTriangle, ArrowUpRight, Check } from 'lucide-react';
import { Card, ScreenHeader, Badge, fmtMoney2 } from '@/components/ui';
import { subscriptions } from '@/data';

export function SubscriptionsScreen() {
  const [cancelled, setCancelled] = useState<string[]>([]);
  const active = subscriptions.filter((s) => !cancelled.includes(s.id));
  const monthlyTotal = active.reduce((s, x) => s + x.monthlyCost, 0);
  const unusedCount = subscriptions.filter((s) => s.status === 'unused' && !cancelled.includes(s.id)).length;
  const unusedMonthly = subscriptions.filter((s) => s.status === 'unused' && !cancelled.includes(s.id)).reduce((s, x) => s + x.monthlyCost, 0);

  return (
    <div className="pb-28">
      <ScreenHeader title="Subscriptions" subtitle="Recurring charges found in your accounts" />

      <div className="px-5">
        {unusedCount > 0 ? (
          <Card className="p-4 border-clay-300/60 bg-clay-50 animate-fadeUp">
            <div className="flex items-start gap-3">
              <div className="w-9 h-9 rounded-full bg-clay-200/60 flex items-center justify-center shrink-0">
                <AlertTriangle size={16} className="text-clay-700" />
              </div>
              <div className="min-w-0">
                <p className="text-[14px] font-semibold text-ink">
                  {unusedCount} subscription{unusedCount > 1 ? 's' : ''} look unused
                </p>
                <p className="text-[13px] text-ink-soft mt-0.5 leading-relaxed">
                  No activity in over a month. Cancelling them would save ${Math.round(unusedMonthly)}/month
                  (${Math.round(unusedMonthly * 12).toLocaleString()}/year).
                </p>
              </div>
            </div>
          </Card>
        ) : (
          <Card className="p-4 bg-sage-50 border-sage-200 animate-fadeUp">
            <div className="flex items-center gap-3">
              <Check size={17} className="text-sage-600" />
              <p className="text-[14px] font-medium text-ink">You're only paying for what you use. Nice work.</p>
            </div>
          </Card>
        )}
      </div>

      <div className="px-5 mt-5">
        <Card className="p-4">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[13px] text-ink-mute">Recurring total</p>
              <p className="text-[24px] font-semibold tracking-tight text-ink mt-0.5">
                ${fmtMoney2(monthlyTotal)}<span className="text-[14px] font-normal text-ink-mute"> / month</span>
              </p>
            </div>
            <div className="text-right">
              <p className="text-[13px] text-ink-mute">Per year</p>
              <p className="text-[16px] font-semibold text-ink-soft mt-0.5">
                ${Math.round(monthlyTotal * 12).toLocaleString()}
              </p>
            </div>
          </div>
        </Card>
      </div>

      <div className="px-5 mt-4">
        <Card className="divide-y divide-line overflow-hidden">
          {subscriptions.map((s) => {
            const isCancelled = cancelled.includes(s.id);
            const isUnused = s.status === 'unused';
            const priceUp = s.status === 'priceIncrease';
            return (
              <div key={s.id} className={`px-4 py-3.5 ${isCancelled ? 'opacity-45' : ''}`}>
                <div className="flex items-center justify-between">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <p className={`text-[15px] font-medium text-ink truncate ${isCancelled ? 'line-through' : ''}`}>{s.name}</p>
                      {isUnused && !isCancelled && <Badge tone="warning">Unused</Badge>}
                      {priceUp && !isCancelled && <Badge tone="warning">Price going up</Badge>}
                    </div>
                    <p className="text-[12px] text-ink-mute mt-0.5">
                      {s.category} · Last used {s.lastUsedLabel} · Renews {s.renewalDate}
                    </p>
                  </div>
                  <div className="text-right ml-3 shrink-0">
                    <p className="text-[15px] font-semibold text-ink">${fmtMoney2(s.monthlyCost)}</p>
                    <p className="text-[11px] text-ink-faint">${Math.round(s.monthlyCost * 12)}/yr</p>
                  </div>
                </div>

                {isUnused && !isCancelled && (
                  <button
                    onClick={() => setCancelled([...cancelled, s.id])}
                    className="mt-2.5 flex items-center gap-1.5 text-[13px] font-semibold text-clay-700 active:opacity-60"
                  >
                    Cancel subscription <ArrowUpRight size={13} />
                  </button>
                )}
                {isCancelled && (
                  <p className="mt-1.5 text-[12px] font-medium text-sage-600">
                    Cancelled — you'll save ${fmtMoney2(s.monthlyCost)}/month at renewal
                  </p>
                )}
              </div>
            );
          })}
        </Card>
      </div>
    </div>
  );
}
