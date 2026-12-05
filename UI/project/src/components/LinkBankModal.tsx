import { useEffect, useMemo, useState } from 'react';
import { Search, X, ShieldCheck, Lock, CheckCircle2, Loader2, ChevronRight, RefreshCw } from 'lucide-react';

export type LinkedAccount = {
  id: string;
  name: string;
  type: string;
  mask: string;
  status: string;
};

type Bank = {
  id: string;
  name: string;
  color: string;
  accounts: { name: string; type: string; mask: string }[];
};

const banks: Bank[] = [
  {
    id: 'chase',
    name: 'Chase',
    color: 'bg-[#0f5aa7]',
    accounts: [
      { name: 'Chase College Checking', type: 'Checking', mask: '•• 9117' },
    ],
  },
  {
    id: 'bofa',
    name: 'Bank of America',
    color: 'bg-[#c0392b]',
    accounts: [
      { name: 'BofA Advantage Savings', type: 'Savings', mask: '•• 2245' },
      { name: 'BofA Customized Cash Rewards', type: 'Credit card', mask: '•• 8830' },
    ],
  },
  {
    id: 'wells',
    name: 'Wells Fargo',
    color: 'bg-[#b8860b]',
    accounts: [{ name: 'Wells Fargo Everyday Checking', type: 'Checking', mask: '•• 5502' }],
  },
  {
    id: 'citi',
    name: 'Citi',
    color: 'bg-[#1a5276]',
    accounts: [{ name: 'Citi Accelerate Savings', type: 'Savings', mask: '•• 4468' }],
  },
  {
    id: 'capone',
    name: 'Capital One',
    color: 'bg-[#1f3a5f]',
    accounts: [{ name: 'Capital One 360 Performance', type: 'Savings', mask: '•• 7714' }],
  },
  {
    id: 'amex',
    name: 'American Express',
    color: 'bg-[#20699a]',
    accounts: [{ name: 'Amex Blue Cash Everyday', type: 'Credit card', mask: '•• 3005' }],
  },
  {
    id: 'ally',
    name: 'Ally Bank',
    color: 'bg-[#4c6b8a]',
    accounts: [
      { name: 'Ally Online Savings', type: 'Savings', mask: '•• 3391' },
      { name: 'Ally Spend', type: 'Checking', mask: '•• 6620' },
    ],
  },
  {
    id: 'schwab',
    name: 'Charles Schwab',
    color: 'bg-[#5a6e7f]',
    accounts: [{ name: 'Schwab Brokerage', type: 'Investments', mask: '•• 1189' }],
  },
  {
    id: 'fidelity',
    name: 'Fidelity',
    color: 'bg-[#4a7c43]',
    accounts: [
      { name: 'Fidelity Cash Management', type: 'Cash management', mask: '•• 6644' },
      { name: 'Fidelity Brokerage', type: 'Investments', mask: '•• 8321' },
    ],
  },
];

type Step = 'search' | 'credentials' | 'mfa' | 'connecting' | 'success';

export function LinkBankModal({
  onClose,
  onLinked,
  reconnectBank,
}: {
  onClose: () => void;
  onLinked: (accounts: LinkedAccount[]) => void;
  reconnectBank?: string;
}) {
  const [step, setStep] = useState<Step>(reconnectBank ? 'credentials' : 'search');
  const [query, setQuery] = useState('');
  const [bank, setBank] = useState<Bank | null>(
    reconnectBank ? banks.find((b) => b.name.startsWith(reconnectBank)) ?? null : null
  );
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [codeError, setCodeError] = useState(false);

  useEffect(() => {
    if (step !== 'connecting') return;
    const t = setTimeout(() => setStep('success'), 2000);
    return () => clearTimeout(t);
  }, [step]);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return banks;
    return banks.filter((b) => b.name.toLowerCase().includes(q));
  }, [query]);

  const credentialsValid = username.trim().length > 0 && password.length >= 4;
  const canVerify = code.replace(/\D/g, '').length === 6;

  const finish = () => {
    if (!bank) return;
    onLinked(
      bank.accounts.map((a, i) => ({
        id: `${bank.id}-${i}-${Date.now()}`,
        name: a.name,
        type: a.type,
        mask: a.mask,
        status: 'Connected',
      }))
    );
  };

  const bankLogo = (b: Bank, size = 'w-10 h-10 text-[15px]') => (
    <div className={`${size} ${b.color} rounded-xl flex items-center justify-center text-white font-semibold shrink-0`}>
      {b.name
        .split(' ')
        .map((w) => w[0])
        .slice(0, 2)
        .join('')}
    </div>
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-ink/40" onClick={step === 'connecting' ? undefined : onClose} />

      <div className="relative w-full max-w-[400px] h-screen md:h-[844px] overflow-hidden">
        {/* Sheet */}
        <div className="absolute bottom-0 inset-x-0 bg-surface rounded-t-[24px] shadow-raise flex flex-col max-h-[86%] animate-fadeUp">
          <div className="pt-3 flex justify-center">
            <div className="w-9 h-1 rounded-full bg-ink-faint/50" />
          </div>

          {step === 'search' && (
            <>
              <div className="px-5 pt-4 pb-3 flex items-center justify-between">
                <div>
                  <h2 className="text-[18px] font-semibold text-ink">Link an account</h2>
                  <p className="text-[12px] text-ink-mute mt-0.5">Search 12,000+ institutions</p>
                </div>
                <button onClick={onClose} className="p-2 rounded-full active:bg-canvas transition-colors">
                  <X size={18} className="text-ink-soft" />
                </button>
              </div>

              <div className="px-5">
                <div className="flex items-center gap-2 rounded-xl bg-canvas border border-line px-3 py-2.5">
                  <Search size={16} className="text-ink-faint shrink-0" />
                  <input
                    autoFocus
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="Bank name, e.g. Chase"
                    className="w-full bg-transparent text-[15px] text-ink placeholder:text-ink-faint outline-none"
                  />
                </div>
              </div>

              <div className="mt-3 px-5 pb-6 overflow-y-auto no-scrollbar">
                {results.length === 0 ? (
                  <p className="text-center text-[13px] text-ink-mute py-8">
                    No banks found for "{query}". Try the full name.
                  </p>
                ) : (
                  <div className="divide-y divide-line">
                    {results.map((b) => (
                      <button
                        key={b.id}
                        onClick={() => {
                          setBank(b);
                          setStep('credentials');
                        }}
                        className="w-full flex items-center gap-3 py-3 text-left active:bg-canvas transition-colors"
                      >
                        {bankLogo(b)}
                        <span className="flex-1 text-[15px] font-medium text-ink">{b.name}</span>
                        <ChevronRight size={15} className="text-ink-faint" />
                      </button>
                    ))}
                  </div>
                )}

                <div className="mt-4 flex items-start gap-2.5 rounded-xl bg-sage-50 p-3.5">
                  <ShieldCheck size={16} className="text-sage-600 mt-0.5 shrink-0" />
                  <p className="text-[12px] text-ink-soft leading-relaxed">
                    FutureMe uses read-only access and 256-bit encryption. We can never move money or
                    make changes to your accounts, and your credentials are never stored.
                  </p>
                </div>
              </div>
            </>
          )}

          {step === 'credentials' && bank && (
            <>
              <div className="px-5 pt-4 pb-1 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  {bankLogo(bank)}
                  <div>
                    <h2 className="text-[17px] font-semibold text-ink">{bank.name}</h2>
                    <p className="text-[12px] text-ink-mute">Secure sign-in</p>
                  </div>
                </div>
                <button
                  onClick={() => (reconnectBank ? onClose() : setStep('search'))}
                  className="p-2 rounded-full active:bg-canvas transition-colors"
                >
                  <X size={18} className="text-ink-soft" />
                </button>
              </div>

              <div className="px-5 pt-4 pb-6 space-y-3.5">
                <div>
                  <label className="text-[12px] font-medium text-ink-soft">Username</label>
                  <input
                    autoFocus
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="you@example.com"
                    className="mt-1.5 w-full rounded-xl bg-canvas border border-line px-3.5 py-2.5 text-[15px] text-ink placeholder:text-ink-faint outline-none focus:border-sage-400 transition-colors"
                  />
                </div>
                <div>
                  <label className="text-[12px] font-medium text-ink-soft">Password</label>
                  <div className="mt-1.5 relative">
                    <input
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Your online banking password"
                      className="w-full rounded-xl bg-canvas border border-line px-3.5 py-2.5 pr-10 text-[15px] text-ink placeholder:text-ink-faint outline-none focus:border-sage-400 transition-colors"
                    />
                    <Lock size={14} className="absolute right-3.5 top-1/2 -translate-y-1/2 text-ink-faint" />
                  </div>
                </div>

                <button
                  disabled={!credentialsValid}
                  onClick={() => setStep('mfa')}
                  className={`w-full rounded-xl py-3 text-[15px] font-semibold transition-colors ${
                    credentialsValid ? 'bg-ink text-canvas active:bg-sage-800' : 'bg-sage-50 text-ink-faint'
                  }`}
                >
                  Sign in securely
                </button>

                <p className="text-[11px] text-ink-faint text-center leading-relaxed">
                  By continuing you agree FutureMe may access your account information on a read-only basis.
                </p>
              </div>
            </>
          )}

          {step === 'mfa' && bank && (
            <>
              <div className="px-5 pt-4 pb-1 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  {bankLogo(bank)}
                  <div>
                    <h2 className="text-[17px] font-semibold text-ink">Verify it's you</h2>
                    <p className="text-[12px] text-ink-mute">Sent to your number ending •• 77</p>
                  </div>
                </div>
                <button onClick={onClose} className="p-2 rounded-full active:bg-canvas transition-colors">
                  <X size={18} className="text-ink-soft" />
                </button>
              </div>

              <div className="px-5 pt-6 pb-8">
                <input
                  autoFocus
                  inputMode="numeric"
                  value={code}
                  onChange={(e) => {
                    setCode(e.target.value.replace(/\D/g, '').slice(0, 6));
                    setCodeError(false);
                  }}
                  placeholder="Enter 6-digit code"
                  className={`w-full text-center text-[22px] tracking-[0.35em] font-semibold text-ink rounded-xl bg-canvas border py-3 outline-none transition-colors ${
                    codeError ? 'border-clay-500' : 'border-line focus:border-sage-400'
                  }`}
                />
                {codeError && (
                  <p className="mt-2 text-center text-[12px] text-clay-700">
                    Enter the full 6-digit code from your messages.
                  </p>
                )}
                <button
                  disabled={!canVerify}
                  onClick={() => setStep('connecting')}
                  className={`mt-5 w-full rounded-xl py-3 text-[15px] font-semibold transition-colors ${
                    canVerify ? 'bg-ink text-canvas active:bg-sage-800' : 'bg-sage-50 text-ink-faint'
                  }`}
                >
                  Verify and connect
                </button>
                <p className="mt-3 text-center text-[12px] text-ink-mute">Didn't get a code? Resend</p>
              </div>
            </>
          )}

          {step === 'connecting' && bank && (
            <div className="px-5 py-14 flex flex-col items-center text-center">
              <div className="relative">
                <Loader2 size={40} className="text-sage-600 animate-spin" />
              </div>
              <h2 className="mt-5 text-[17px] font-semibold text-ink">Connecting to {bank.name}</h2>
              <p className="mt-1.5 text-[13px] text-ink-mute max-w-[240px] leading-relaxed">
                Finding your accounts and recent transactions. This usually takes a few seconds.
              </p>
            </div>
          )}

          {step === 'success' && bank && (
            <div className="px-5 pb-8">
              <div className="pt-8 flex flex-col items-center text-center">
                <div className="w-14 h-14 rounded-full bg-sage-100 flex items-center justify-center">
                  <CheckCircle2 size={28} className="text-sage-600" />
                </div>
                <h2 className="mt-4 text-[18px] font-semibold text-ink">{bank.name} connected</h2>
                <p className="mt-1 text-[13px] text-ink-mute">
                  {bank.accounts.length} account{bank.accounts.length > 1 ? 's' : ''} found
                </p>
              </div>

              <div className="mt-5 rounded-xl border border-line divide-y divide-line overflow-hidden">
                {bank.accounts.map((a) => (
                  <div key={a.mask} className="flex items-center justify-between px-4 py-3">
                    <div>
                      <p className="text-[14px] font-medium text-ink">{a.name}</p>
                      <p className="text-[12px] text-ink-mute">{a.type} {a.mask}</p>
                    </div>
                    <CheckCircle2 size={16} className="text-sage-500 shrink-0" />
                  </div>
                ))}
              </div>

              <button
                onClick={finish}
                className="mt-5 w-full rounded-xl bg-ink text-canvas py-3 text-[15px] font-semibold active:bg-sage-800 transition-colors"
              >
                Done
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
