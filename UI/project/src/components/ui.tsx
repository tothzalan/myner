import { ReactNode } from 'react';

export function Card({ children, className = '', onClick }: { children: ReactNode; className?: string; onClick?: () => void }) {
  const base =
    'bg-surface border border-line rounded-2xl shadow-card';
  if (onClick) {
    return (
      <button onClick={onClick} className={`${base} ${className} w-full text-left active:scale-[0.985] transition-transform`}>
        {children}
      </button>
    );
  }
  return <div className={`${base} ${className}`}>{children}</div>;
}

export function SectionLabel({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between px-1 mt-7 mb-2.5">
      <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-mute">{children}</span>
      {right}
    </div>
  );
}

export function Progress({ value, max, tone = 'sage', height = 'h-1.5' }: { value: number; max: number; tone?: 'sage' | 'clay' | 'ink'; height?: string }) {
  const pct = Math.min(100, Math.max(0, (value / max) * 100));
  const bg = tone === 'sage' ? 'bg-sage-500' : tone === 'clay' ? 'bg-clay-400' : 'bg-ink';
  return (
    <div className={`${height} w-full bg-sage-50 rounded-full overflow-hidden`}>
      <div className={`${height} ${bg} rounded-full transition-all duration-700`} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Money({ amount, size = 'md', tone = 'ink' }: { amount: number; size?: 'lg' | 'md' | 'sm'; tone?: 'ink' | 'sage' | 'clay' | 'mute' }) {
  const sizes = { lg: 'text-[32px] leading-tight font-semibold tracking-tight', md: 'text-[17px] font-semibold', sm: 'text-[13px] font-medium' };
  const tones = { ink: 'text-ink', sage: 'text-sage-600', clay: 'text-clay-600', mute: 'text-ink-soft' };
  return (
    <span className={`${sizes[size]} ${tones[tone]}`}>
      {amount < 0 ? '-' : ''}${Math.abs(amount).toLocaleString('en-US', { maximumFractionDigits: 0 })}
    </span>
  );
}

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'positive' | 'warning' }) {
  const tones = {
    neutral: 'bg-sage-50 text-ink-soft',
    positive: 'bg-sage-100 text-sage-700',
    warning: 'bg-clay-100 text-clay-700',
  };
  return (
    <span className={`${tones[tone]} text-[11px] font-medium px-2 py-0.5 rounded-full`}>{children}</span>
  );
}

export function ScreenHeader({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <div className="px-5 pt-8 pb-2">
      <h1 className="text-[26px] font-semibold tracking-tight text-ink">{title}</h1>
      {subtitle && <p className="text-[14px] text-ink-mute mt-1">{subtitle}</p>}
    </div>
  );
}

export function fmtMoney(n: number, decimals = false): string {
  return n.toLocaleString('en-US', { maximumFractionDigits: 0 }) + (decimals ? '' : '');
}

export function fmtMoney2(n: number): string {
  return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
