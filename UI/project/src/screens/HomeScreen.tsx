import { useState } from 'react';
import { ArrowUpRight, ChevronRight, PiggyBank, CalendarClock, Sparkles, TrendingDown, Bell, WalletCards, Target, Plus, CircleEllipsis } from 'lucide-react';
import { Card, SectionLabel, Progress, Badge, fmtMoney2 } from '@/components/ui';
import { overview, savingsProgress, upcomingBills, spendingByCategory, savingsOpportunities } from '@/data';
import type { TabId } from '@/components/TabBar';

export function HomeScreen({ onNavigate }: { onNavigate: (t: TabId) => void }) {
  const [dismissed, setDismissed] = useState<string[]>([]);
  const opportunities = savingsOpportunities.filter((o) => !dismissed.includes(o.id));
  const totalOpportunity = opportunities.reduce((s, o) => s + o.monthly, 0);
  const savedPct = Math.round((savingsProgress.saved / savingsProgress.target) * 100);
  const used = Math.round((overview.monthlySpend / overview.monthlyBudget) * 100);

  const spendingTotal = spendingByCategory.reduce((sum, category) => sum + category.amount, 0);
  const chartColors = ['#4C7150', '#D2A455', '#DFA99D', '#7EA47E', '#A06F2F', '#826AA8', '#8A958F'];

  let chartCursor = 0;
  const donutStops = spendingByCategory.map((category, index) => {
    const start = chartCursor;
    chartCursor += (category.amount / spendingTotal) * 100;
    return `${chartColors[index]} ${start}% ${chartCursor}%`;
  }).join(', ');

  const monthlySavingTarget = Math.min(overview.safeToSpend, Math.round((overview.monthlySalary - overview.monthlySpend) * 0.35));
  const dailySavingTarget = Math.max(0, Math.floor(monthlySavingTarget / 30));
  const remainingForGoal = savingsProgress.target - savingsProgress.saved;
  const goalMonthlyTarget = Math.ceil(remainingForGoal / 12);

  return (
    <div className="pb-28">
      <header className="px-5 pt-7 pb-1 flex items-start justify-between">
        <div>
          <p className="text-[12px] font-medium uppercase tracking-[0.14em] text-sage-600">Monday, December 5</p>
          <h1 className="mt-1 text-[28px] leading-tight font-semibold tracking-tight text-ink">Good morning, {overview.name}</h1>
          <p className="mt-1 text-[13px] text-ink-mute">Your finances are on track</p>
        </div>
        <button aria-label="Notifications" className="mt-1 relative w-10 h-10 rounded-full border border-line bg-surface shadow-card flex items-center justify-center active:scale-95 transition-transform">
          <Bell size={18} strokeWidth={1.8} className="text-ink-soft" />
          <span className="absolute top-2 right-2 w-2 h-2 bg-clay-500 rounded-full ring-2 ring-surface" />
        </button>
      </header>

      {/* Primary balance card */}
      <div className="px-5 mt-5">
        <Card className="relative overflow-hidden p-5 animate-fadeUp border-sage-700/10">
          <div className="absolute -right-12 -top-16 w-44 h-44 rounded-full bg-sage-100/80" />
          <div className="absolute -right-4 top-2 w-24 h-24 rounded-full border border-sage-200/70" />
          <div className="relative">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <WalletCards size={15} className="text-sage-700" />
                  <p className="text-[12px] font-semibold uppercase tracking-[0.11em] text-sage-700">Safe to spend</p>
                </div>
                <p className="mt-2 text-[38px] leading-none font-semibold tracking-[-0.04em] text-ink">
                  ${overview.safeToSpend.toLocaleString()}
                </p>
              </div>
              <Badge tone="positive">On track</Badge>
            </div>

            <p className="mt-2 text-[13px] text-ink-mute">Available until your next paycheck</p>

            <div className="mt-5 grid grid-cols-2 gap-2">
              <div className="rounded-xl bg-sage-50 px-3 py-2.5">
                <p className="text-[10px] font-semibold uppercase tracking-wide text-ink-mute">This month</p>
                <p className="mt-1 text-[15px] font-semibold text-ink">${overview.monthlySpend.toLocaleString()}</p>
              </div>
              <div className="rounded-xl bg-sage-50 px-3 py-2.5">
                <p className="text-[10px] font-semibold uppercase tracking-wide text-ink-mute">Remaining</p>
                <p className="mt-1 text-[15px] font-semibold text-ink">${(overview.monthlyBudget - overview.monthlySpend).toLocaleString()}</p>
              </div>
            </div>

            <div className="mt-4">
              <div className="flex items-center justify-between mb-2 text-[11px] text-ink-mute">
                <span>Monthly budget</span>
                <span className="font-semibold text-ink-soft">{used}% used</span>
              </div>
              <Progress value={overview.monthlySpend} max={overview.monthlyBudget} height="h-2" />
            </div>
          </div>
        </Card>
      </div>

      {/* Quick actions */}
      <div className="px-5 mt-3 grid grid-cols-3 gap-2.5">
        <button onClick={() => onNavigate('chat')} className="rounded-2xl border border-line bg-surface px-2 py-3 flex flex-col items-center gap-2 shadow-card active:scale-[0.97] transition-transform">
          <span className="w-9 h-9 rounded-full bg-sage-100 flex items-center justify-center"><Sparkles size={17} className="text-sage-700" /></span>
          <span className="text-[11px] font-semibold text-ink">Ask Myner</span>
        </button>
        <button onClick={() => onNavigate('subscriptions')} className="rounded-2xl border border-line bg-surface px-2 py-3 flex flex-col items-center gap-2 shadow-card active:scale-[0.97] transition-transform">
          <span className="w-9 h-9 rounded-full bg-clay-100 flex items-center justify-center"><CircleEllipsis size={17} className="text-clay-700" /></span>
          <span className="text-[11px] font-semibold text-ink">Subscriptions</span>
        </button>
        <button onClick={() => onNavigate('goals')} className="rounded-2xl border border-line bg-surface px-2 py-3 flex flex-col items-center gap-2 shadow-card active:scale-[0.97] transition-transform">
          <span className="w-9 h-9 rounded-full bg-sage-100 flex items-center justify-center"><Plus size={17} className="text-sage-700" /></span>
          <span className="text-[11px] font-semibold text-ink">Add money</span>
        </button>
      </div>

      {/* Savings progress */}
      <div className="px-5 mt-3">
        <Card className="p-4 animate-fadeUp">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="w-11 h-11 rounded-full bg-sage-100 flex items-center justify-center shrink-0">
                <Target size={19} className="text-sage-700" />
              </div>
              <div>
                <p className="text-[12px] text-ink-mute">Emergency fund</p>
                <p className="mt-0.5 text-[20px] leading-tight font-semibold text-ink">
                  ${savingsProgress.saved.toLocaleString()}
                </p>
                <p className="mt-1 text-[11px] text-ink-mute">of ${savingsProgress.target.toLocaleString()} · {savedPct}% complete</p>
              </div>
            </div>
            <Badge tone="positive">+{savingsProgress.monthsAhead} mo</Badge>
          </div>
          <div className="mt-3">
            <Progress value={savingsProgress.saved} max={savingsProgress.target} height="h-1.5" />
          </div>
        </Card>
      </div>

      {/* Smart saving widget */}
      <div className="px-5 mt-3">
        <Card className="p-4 animate-fadeUp">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-[13px] font-medium text-ink-mute">Smart saving</p>
              <p className="mt-1 text-[22px] leading-tight font-semibold text-ink">
                Save ${dailySavingTarget} today
              </p>
              <p className="mt-1 text-[12px] text-ink-soft leading-relaxed">
                Aim for ${monthlySavingTarget}/month. That keeps your goal pace comfortable.
              </p>
            </div>
            <div className="w-10 h-10 rounded-full bg-sage-100 flex items-center justify-center shrink-0">
              <PiggyBank size={18} className="text-sage-700" />
            </div>
          </div>
          <div className="mt-3 pt-3 border-t border-line flex items-center justify-between">
            <span className="text-[12px] text-ink-mute">Goal catch-up</span>
            <span className="text-[13px] font-semibold text-sage-700">${goalMonthlyTarget}/month</span>
          </div>
        </Card>
      </div>

      {/* Monthly spending */}
      <div className="px-5">
        <SectionLabel
          right={
            <span className="flex items-center gap-1 text-[12px] font-medium text-sage-600">
              <TrendingDown size={13} /> {overview.monthOverMonth}% vs last month
            </span>
          }
        >
          This month
        </SectionLabel>
        <Card className="p-5 animate-fadeUp">
          <div className="flex items-baseline justify-between">
            <div>
              <p className="text-[13px] text-ink-mute">Monthly spending</p>
              <p className="mt-1 text-[24px] font-semibold tracking-tight text-ink">
                ${overview.monthlySpend.toLocaleString()}
              </p>
            </div>
            <p className="text-[13px] text-ink-mute">
              of ${overview.monthlyBudget.toLocaleString()} budget
            </p>
          </div>
          <div className="mt-4">
            <Progress value={overview.monthlySpend} max={overview.monthlyBudget} height="h-2" />
          </div>
          <div className="spending-chart-layout mt-5 grid grid-cols-1 gap-5 items-center">
            <div
              className="relative w-[148px] h-[148px] rounded-full justify-self-center"
              style={{ background: `conic-gradient(${donutStops})` }}
              role="img"
              aria-label="Donut chart of monthly spending by category"
            >
              <div className="absolute inset-[24px] rounded-full bg-surface flex flex-col items-center justify-center">
                <span className="chart-label text-[10px] text-ink-mute">Spent</span>
                <span className="text-[15px] font-semibold text-ink">${overview.monthlySpend.toLocaleString()}</span>
              </div>
            </div>
            <div className="chart-legend w-full space-y-1 min-w-0">
              {spendingByCategory.slice(0, 5).map((category, index) => (
                <div key={category.name} className="flex items-center justify-between gap-2 rounded-lg bg-canvas px-2.5 py-1.5">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: chartColors[index] }} />
                    <span className="text-[10px] text-ink-soft leading-tight break-words min-w-0">{category.name}</span>
                  </div>
                  <span className="text-[10px] font-semibold text-ink shrink-0">${category.amount}</span>
                </div>
              ))}
            </div>
          </div>
        </Card>
      </div>

      {/* Upcoming bills */}
      <div className="px-5">
        <SectionLabel
          right={
            <button onClick={() => onNavigate('subscriptions')} className="flex items-center text-[12px] font-medium text-sage-700">
              All recurring <ChevronRight size={13} />
            </button>
          }
        >
          <span className="flex items-center gap-1.5"><CalendarClock size={13} /> Upcoming bills</span>
        </SectionLabel>
        <Card className="divide-y divide-line overflow-hidden animate-fadeUp">
          {upcomingBills.slice(0, 4).map((b) => (
            <div key={b.id} className="flex items-center justify-between px-4 py-3">
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-9 h-9 rounded-full bg-sage-50 flex items-center justify-center shrink-0">
                  <span className="text-[10px] font-semibold text-sage-700">{b.dueDate.split(' ')[1]}</span>
                </div>
                <div className="min-w-0">
                  <p className="text-[14px] font-medium text-ink truncate">{b.name}</p>
                  <p className="text-[12px] text-ink-mute">
                    Due {b.dueDate}{b.daysAway === 0 ? ' · today' : ` · in ${b.daysAway} days`}
                  </p>
                </div>
              </div>
              <p className="text-[15px] font-semibold text-ink ml-3">${fmtMoney2(b.amount)}</p>
            </div>
          ))}
        </Card>
      </div>

      {/* Savings opportunities */}
      <div className="px-5">
        <SectionLabel
          right={
            totalOpportunity > 0 ? (
              <span className="text-[12px] font-medium text-sage-600">
                ${totalOpportunity}/mo possible
              </span>
            ) : undefined
          }
        >
          <span className="flex items-center gap-1.5"><Sparkles size={13} /> Savings opportunities</span>
        </SectionLabel>
        {opportunities.length === 0 ? (
          <Card className="p-5">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-full bg-sage-100 flex items-center justify-center">
                <PiggyBank size={17} className="text-sage-700" />
              </div>
              <p className="text-[14px] text-ink-soft">You're all caught up. No new opportunities right now.</p>
            </div>
          </Card>
        ) : (
          <div className="space-y-3">
            {opportunities.map((o) => (
              <Card key={o.id} className="p-4 animate-fadeUp">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="text-[15px] font-semibold text-ink">{o.title}</p>
                    </div>
                    <p className="text-[13px] text-ink-soft mt-1 leading-relaxed">{o.detail}</p>
                    <button
                      onClick={() => onNavigate(o.id === 'o1' ? 'subscriptions' : 'insights')}
                      className="mt-3 inline-flex items-center gap-1.5 text-[13px] font-semibold text-sage-700 active:opacity-60"
                    >
                      {o.cta} <ArrowUpRight size={14} />
                    </button>
                  </div>
                  <span className="shrink-0 text-[13px] font-semibold text-sage-600">+${o.monthly}/mo</span>
                </div>
              </Card>
            ))}
            <button
              onClick={() => setDismissed(savingsOpportunities.map((o) => o.id))}
              className="w-full text-center text-[13px] text-ink-mute py-1 active:opacity-60"
            >
              Dismiss all for now
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
