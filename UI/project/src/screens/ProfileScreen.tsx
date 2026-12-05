import { useState } from 'react';
import { ChevronRight, ShieldCheck, Link2, Sparkles, Bell, Lock, CircleHelp, RefreshCw, Plus, Eye, Palette, Target, Repeat, Moon } from 'lucide-react';
import { Card, ScreenHeader } from '@/components/ui';
import { connectedAccounts } from '@/data';
import { LinkBankModal, LinkedAccount } from '@/components/LinkBankModal';
import type { LucideIcon } from 'lucide-react';
import type { TabId } from '@/components/TabBar';

type PrefRow = { label: string; options: string[]; value: string; key: string };

const prefRows: PrefRow[] = [
  { label: 'Risk tolerance', options: ['Conservative', 'Balanced', 'Growth'], value: 'Balanced', key: 'risk' },
  { label: 'Saving style', options: ['Automatic', 'Manual review'], value: 'Automatic', key: 'style' },
  { label: 'Insight frequency', options: ['Weekly', 'Monthly'], value: 'Weekly', key: 'freq' },
];

function Toggle({
  on,
  onToggle,
  variant = 'default',
}: {
  on: boolean;
  onToggle: () => void;
  variant?: 'default' | 'contrast';
}) {
  const trackClass =
    variant === 'contrast'
      ? on
        ? 'bg-black border-black'
        : 'bg-white border-black'
      : on
      ? 'bg-sage-500 border-sage-500'
      : 'bg-ink-faint/50 border-ink-faint/50';

  const knobClass =
    variant === 'contrast'
      ? on
        ? 'bg-white translate-x-[20px]'
        : 'bg-black translate-x-[3px]'
      : on
      ? 'bg-white translate-x-[20px]'
      : 'bg-white translate-x-[3px]';

  return (
    <button
      type="button"
      role="switch"
      onClick={onToggle}
      className={`relative w-[46px] h-[28px] shrink-0 rounded-full border transition-colors duration-200 ${trackClass}`}
      aria-pressed={on}
      aria-checked={on}
      aria-label={on ? 'Turn off setting' : 'Turn on setting'}
    >
      <span
        className={`absolute top-[2px] left-0 w-[22px] h-[22px] rounded-full shadow-sm transition-transform duration-200 ${knobClass}`}
      />
    </button>
  );
}

export function ProfileScreen({ onNavigate }: { onNavigate: (tab: TabId) => void }) {
  const [accounts, setAccounts] = useState<LinkedAccount[]>(connectedAccounts);
  const [linking, setLinking] = useState<{ open: boolean; reconnectBank?: string }>({ open: false });
  const [prefs, setPrefs] = useState<Record<string, string>>(
    Object.fromEntries(prefRows.map((p) => [p.key, p.value]))
  );
  const [toggles, setToggles] = useState<Record<string, boolean>>({
    payday: true,
    alerts: true,
    biometric: true,
    dataSharing: false,
  });
  const [textSize, setTextSize] = useState<'normal' | 'large' | 'extra-large'>(() =>
    (localStorage.getItem('futureme-text-size') as 'normal' | 'large' | 'extra-large') || 'normal'
  );
  const [highContrast, setHighContrast] = useState(() =>
    localStorage.getItem('futureme-high-contrast') === 'true'
  );
  const [theme, setTheme] = useState<'original' | 'ocean' | 'lavender' | 'warm'>(() =>
    (localStorage.getItem('futureme-theme') as 'original' | 'ocean' | 'lavender' | 'warm') || 'original'
  );
  const [darkMode, setDarkMode] = useState(() =>
    localStorage.getItem('futureme-dark-mode') === 'true'
  );

  const applyTextSize = (size: 'normal' | 'large' | 'extra-large') => {
    setTextSize(size);
    localStorage.setItem('futureme-text-size', size);
    document.documentElement.dataset.textSize = size;
  };

  const applyHighContrast = (enabled: boolean) => {
    setHighContrast(enabled);
    localStorage.setItem('futureme-high-contrast', String(enabled));
    document.documentElement.dataset.highContrast = String(enabled);
  };

  const applyTheme = (value: 'original' | 'ocean' | 'lavender' | 'warm') => {
    setTheme(value);
    localStorage.setItem('futureme-theme', value);
    document.documentElement.dataset.theme = value;
  };

  const applyDarkMode = (enabled: boolean) => {
    setDarkMode(enabled);
    localStorage.setItem('futureme-dark-mode', String(enabled));
    document.documentElement.dataset.darkMode = String(enabled);
  };

  const handleLinked = (newAccounts: LinkedAccount[]) => {
    setLinking({ open: false });
    setAccounts((prev) => {
      const withoutReplaced = prev.filter(
        (a) => !(linking.reconnectBank && a.status === 'Reconnect' && a.name.startsWith(linking.reconnectBank))
      );
      const existing = new Set(withoutReplaced.map((a) => a.name + a.mask));
      return [...withoutReplaced, ...newAccounts.filter((a) => !existing.has(a.name + a.mask))];
    });
  };

  return (
    <div className="pb-28">
      <ScreenHeader title="Profile" />

      <div className="px-5">
        <Card className="p-5 flex items-center gap-4 animate-fadeUp">
          <div className="w-14 h-14 rounded-full bg-sage-100 flex items-center justify-center">
            <span className="text-[20px] font-semibold text-sage-700">AM</span>
          </div>
          <div className="min-w-0">
            <p className="text-[17px] font-semibold text-ink">Alex Morgan</p>
            <p className="text-[13px] text-ink-mute">alex.morgan@me.com · Member since 2023</p>
          </div>
        </Card>
      </div>

      <div className="px-5 mt-6">
        <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-mute px-1 mb-2">Planning</p>
        <Card className="divide-y divide-line overflow-hidden">
          <button onClick={() => onNavigate('goals')} className="w-full flex items-center justify-between px-4 py-3.5 active:bg-canvas transition-colors">
            <span className="flex items-center gap-3 text-[14px] font-medium text-ink"><Target size={16} className="text-sage-700" /> Savings goals</span>
            <ChevronRight size={16} className="text-ink-faint" />
          </button>
          <button onClick={() => onNavigate('subscriptions')} className="w-full flex items-center justify-between px-4 py-3.5 active:bg-canvas transition-colors">
            <span className="flex items-center gap-3 text-[14px] font-medium text-ink"><Repeat size={16} className="text-sage-700" /> Bills & subscriptions</span>
            <ChevronRight size={16} className="text-ink-faint" />
          </button>
        </Card>
      </div>

      <div className="px-5 mt-6">
        <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-mute px-1 mb-2">Accessibility</p>
        <Card className="divide-y divide-line overflow-hidden">
          <div className="px-4 py-4">
            <div className="flex items-center gap-3 mb-3">
              <div className="w-8 h-8 rounded-full bg-sage-50 flex items-center justify-center shrink-0">
                <Eye size={16} className="text-ink-soft" />
              </div>
              <div>
                <p className="text-[14px] font-medium text-ink">Text size</p>
                <p className="text-[12px] text-ink-mute">Make content easier to read</p>
              </div>
            </div>
            <div className="flex gap-2" role="group" aria-label="Text size">
              {([
                ['normal', 'Normal'],
                ['large', 'Large'],
                ['extra-large', 'Extra large'],
              ] as const).map(([value, label]) => (
                <button
                  key={value}
                  onClick={() => applyTextSize(value)}
                  aria-pressed={textSize === value}
                  className={`flex-1 rounded-lg py-2 text-[12px] font-semibold ${textSize === value ? 'bg-ink text-canvas' : 'bg-canvas text-ink'}`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <div className="flex items-center justify-between px-4 py-4">
            <div className="flex items-center gap-3 min-w-0">
              <div className="w-8 h-8 rounded-full bg-sage-50 flex items-center justify-center shrink-0">
                <Eye size={16} className="text-ink-soft" />
              </div>
              <div className="min-w-0">
                <p className="text-[14px] font-medium text-ink">High contrast</p>
                <p className="text-[12px] text-ink-mute">Darken text and borders</p>
              </div>
            </div>
            <Toggle on={highContrast} onToggle={() => applyHighContrast(!highContrast)} variant="contrast" />
          </div>
          <div className="px-4 py-4">
            <div className="flex items-center gap-3 mb-3">
              <div className="w-8 h-8 rounded-full bg-sage-50 flex items-center justify-center shrink-0">
                <Palette size={16} className="text-ink-soft" />
              </div>
              <div>
                <p className="text-[14px] font-medium text-ink">Color theme</p>
                <p className="text-[12px] text-ink-mute">Choose your preferred palette</p>
              </div>
            </div>
            <div className="grid grid-cols-4 gap-2" role="radiogroup" aria-label="Color theme">
              {([
                ['original', 'Original', '#5F8A62'],
                ['ocean', 'Ocean', '#4F86A6'],
                ['lavender', 'Lavender', '#826AA8'],
                ['warm', 'Warm', '#B06C50'],
              ] as const).map(([value, label, color]) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={theme === value}
                  onClick={() => applyTheme(value)}
                  className={`flex flex-col items-center gap-1.5 rounded-xl border py-2.5 transition-colors ${
                    theme === value ? 'border-ink bg-sage-50' : 'border-line bg-canvas'
                  }`}
                >
                  <span
                    className={`w-8 h-8 rounded-full border-2 ${theme === value ? 'border-ink' : 'border-white'}`}
                    style={{ backgroundColor: color, boxShadow: '0 0 0 1px rgba(31,42,36,.12)' }}
                  />
                  <span className="text-[10px] font-semibold text-ink">{label}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="flex items-center justify-between px-4 py-4">
            <div className="flex items-center gap-3 min-w-0">
              <div className="w-8 h-8 rounded-full bg-sage-50 flex items-center justify-center shrink-0">
                <Moon size={16} className="text-ink-soft" />
              </div>
              <div className="min-w-0">
                <p className="text-[14px] font-medium text-ink">Dark mode</p>
                <p className="text-[12px] text-ink-mute">Use a darker app appearance</p>
              </div>
            </div>
            <Toggle on={darkMode} onToggle={() => applyDarkMode(!darkMode)} />
          </div>
        </Card>
      </div>

      <div className="px-5 mt-6">
        <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-mute px-1 mb-2">Financial preferences</p>
        <Card className="divide-y divide-line overflow-hidden">
          {prefRows.map((p) => (
            <div key={p.key} className="px-4 py-3.5">
              <div className="flex items-center justify-between">
                <p className="text-[14px] text-ink">{p.label}</p>
              </div>
              <div className="flex gap-2 mt-2.5">
                {p.options.map((opt) => {
                  const selected = prefs[p.key] === opt;
                  return (
                    <button
                      key={opt}
                      onClick={() => setPrefs({ ...prefs, [p.key]: opt })}
                      className={`flex-1 rounded-lg py-1.5 text-[12px] font-medium transition-colors ${
                        selected ? 'bg-ink text-canvas' : 'bg-canvas text-ink-soft active:bg-sage-50'
                      }`}
                    >
                      {opt}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </Card>
      </div>

      <div className="px-5 mt-6">
        <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-mute px-1 mb-2 flex items-center gap-1.5">
          <Link2 size={12} /> Connected accounts
        </p>
        <Card className="divide-y divide-line overflow-hidden">
          {accounts.map((a) => (
            <button
              key={a.id}
              onClick={() => setLinking({ open: true, reconnectBank: a.status === 'Reconnect' ? a.name.split(' ')[0] : undefined })}
              className="w-full flex items-center justify-between px-4 py-3 text-left active:bg-canvas transition-colors"
            >
              <div className="min-w-0">
                <p className="text-[14px] font-medium text-ink truncate">{a.name}</p>
                <p className="text-[12px] text-ink-mute">{a.type} {a.mask}</p>
              </div>
              {a.status === 'Connected' ? (
                <span className="flex items-center gap-1 text-[12px] font-medium text-sage-600 shrink-0 ml-3">
                  <ShieldCheck size={13} /> Connected
                </span>
              ) : (
                <span className="flex items-center gap-1 text-[12px] font-semibold text-clay-700 shrink-0 ml-3">
                  <RefreshCw size={12} /> Reconnect
                </span>
              )}
            </button>
          ))}
        </Card>
        <button
          onClick={() => setLinking({ open: true })}
          className="mt-2 w-full flex items-center justify-center gap-1.5 rounded-xl border border-line bg-surface py-2.5 text-[14px] font-semibold text-ink active:bg-canvas"
        >
          <Plus size={16} /> Link another account
        </button>
      </div>

      <div className="px-5 mt-6">
        <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-mute px-1 mb-2">Privacy & notifications</p>
        <Card className="divide-y divide-line overflow-hidden">
          {[
            { key: 'payday', icon: Sparkles, label: 'Payday nudges', desc: 'A quiet reminder the morning after payday' },
            { key: 'alerts', icon: Bell, label: 'Bill alerts', desc: 'Reminders 3 days before a bill is due' },
            { key: 'biometric', icon: Lock, label: 'Require Face ID', desc: 'Lock the app when not in use' },
            { key: 'dataSharing', icon: ShieldCheck, label: 'Share anonymized data', desc: 'Help improve household comparisons' },
          ].map(({ key, icon: Icon, label, desc }) => (
            <div key={key} className="flex items-center justify-between px-4 py-3.5">
              <div className="flex items-center gap-3 min-w-0">
                <div className="w-8 h-8 rounded-full bg-sage-50 flex items-center justify-center shrink-0">
                  <Icon size={15} className="text-ink-soft" />
                </div>
                <div className="min-w-0">
                  <p className="text-[14px] font-medium text-ink">{label}</p>
                  <p className="text-[12px] text-ink-mute truncate">{desc}</p>
                </div>
              </div>
              <Toggle on={toggles[key]} onToggle={() => setToggles({ ...toggles, [key]: !toggles[key] })} />
            </div>
          ))}
        </Card>
      </div>

      <div className="px-5 mt-6">
        <Card className="divide-y divide-line overflow-hidden">
          {['Export my data', 'Close account'].map((label) => (
            <button key={label} className="w-full flex items-center justify-between px-4 py-3.5 active:bg-canvas transition-colors">
              <span className="text-[14px] text-ink">{label}</span>
              <ChevronRight size={16} className="text-ink-faint" />
            </button>
          ))}
        </Card>
        <p className="text-center text-[12px] text-ink-faint mt-5 flex items-center justify-center gap-1">
          <CircleHelp size={12} /> FutureMe v2.4.1
        </p>
      </div>

      {linking.open && (
        <LinkBankModal
          reconnectBank={linking.reconnectBank}
          onClose={() => setLinking({ open: false })}
          onLinked={handleLinked}
        />
      )}
    </div>
  );
}
