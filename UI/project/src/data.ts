export type Insight = {
  id: string;
  title: string;
  explanation: string;
  annualImpact: number;
  action: string;
  tone: 'positive' | 'neutral' | 'warning';
};

export type Goal = {
  id: string;
  name: string;
  saved: number;
  target: number;
  monthlyContribution: number;
  suggestedMonthly: number;
  etaMonths: number;
  accent: 'sage' | 'clay' | 'ink';
};

export type Subscription = {
  id: string;
  name: string;
  category: string;
  monthlyCost: number;
  lastUsedDaysAgo: number | null;
  lastUsedLabel: string;
  status: 'active' | 'unused' | 'priceIncrease';
  renewalDate: string;
};

export type UpcomingBill = {
  id: string;
  name: string;
  amount: number;
  dueDate: string;
  daysAway: number;
};

export const overview = {
  name: 'Alex',
  totalSavings: 18420,
  savingsTarget: 30000,
  monthlySpend: 3482,
  monthlyBudget: 3900,
  monthOverMonth: -4.2,
  netWorth: 62480,
  monthlySalary: 7200,
  safeToSpend: 1240,
};

export const savingsProgress = {
  saved: 18420,
  target: 30000,
  label: 'Emergency fund',
  monthsAhead: 2,
};

export const upcomingBills: UpcomingBill[] = [
  { id: 'b1', name: 'Rent — Maplewood Apartments', amount: 1950, dueDate: 'Dec 1', daysAway: 0 },
  { id: 'b2', name: 'Electricity — ConEd', amount: 87.4, dueDate: 'Dec 9', daysAway: 5 },
  { id: 'b3', name: 'Internet — Verizon Fios', amount: 64.99, dueDate: 'Dec 12', daysAway: 8 },
  { id: 'b4', name: 'Spotify Family', amount: 16.99, dueDate: 'Dec 14', daysAway: 10 },
  { id: 'b5', name: 'Auto insurance — GEICO', amount: 141.2, dueDate: 'Dec 18', daysAway: 14 },
];

export const spendingByCategory = [
  { name: 'Rent & utilities', amount: 2014, budget: 2014 },
  { name: 'Groceries', amount: 486, budget: 520 },
  { name: 'Food delivery', amount: 247, budget: 160 },
  { name: 'Transport', amount: 158, budget: 180 },
  { name: 'Shopping', amount: 231, budget: 300 },
  { name: 'Subscriptions', amount: 118, budget: 95 },
  { name: 'Everything else', amount: 228, budget: 250 },
];

export const savingsOpportunities = [
  {
    id: 'o1',
    title: 'Cancel unused subscriptions',
    detail: 'You could save approximately $18/month by cancelling unused subscriptions.',
    monthly: 18,
    cta: 'Review subscriptions',
  },
  {
    id: 'o2',
    title: 'Trim food delivery spend',
    detail: 'Delivery orders are up 24% this quarter. Cutting back to 3 orders a month saves ~$52.',
    monthly: 52,
    cta: 'Set a delivery limit',
  },
  {
    id: 'o3',
    title: 'Renegotiate internet plan',
    detail: 'Fios promotional pricing ended. Comparable plans in your area average $49.99.',
    monthly: 15,
    cta: 'See options',
  },
];

export const insights: Insight[] = [
  {
    id: 'i1',
    title: 'You spend 24% more on food delivery than similar households',
    explanation:
      'Households with your income and household size in Brooklyn spend about $199/month on delivery. You averaged $247 over the last 3 months, with a peak between 8–10pm on weekends.',
    annualImpact: 576,
    action: 'Cap delivery at 3 orders per month. We will nudge you before checkout when you approach the limit.',
    tone: 'warning',
  },
  {
    id: 'i2',
    title: 'Your spending usually increases 3 days after payday',
    explanation:
      'Within 72 hours of each deposit, discretionary spending jumps ~38% (average $310 vs $225 on other days). The effect fades by day 6 of the pay cycle.',
    annualImpact: 1020,
    action: 'Move $150 to your Home Down Payment goal the morning after payday, before the spending window opens.',
    tone: 'neutral',
  },
  {
    id: 'i3',
    title: 'You have kept grocery spending flat for 11 months',
    explanation:
      'Groceries have stayed between $462 and $486/month since January while local prices rose ~4%. That is real discipline worth protecting.',
    annualImpact: 288,
    action: 'Keep your current grocery routine. Consider adding the saved room to your Emergency Fund.',
    tone: 'positive',
  },
  {
    id: 'i4',
    title: 'Your emergency fund earns 0.01% APY',
    explanation:
      'Your $18,420 emergency fund sits in a Big Bank savings account earning about $1.50/month. High-yield accounts currently pay 4.25% APY.',
    annualImpact: 775,
    action: 'Move the fund to a high-yield savings account. Same access, no risk, roughly $65 more per month.',
    tone: 'positive',
  },
];

export const goals: Goal[] = [
  {
    id: 'g1',
    name: 'Emergency Fund',
    saved: 18420,
    target: 30000,
    monthlyContribution: 450,
    suggestedMonthly: 500,
    etaMonths: 24,
    accent: 'sage',
  },
  {
    id: 'g2',
    name: 'Home Down Payment',
    saved: 12750,
    target: 90000,
    monthlyContribution: 700,
    suggestedMonthly: 900,
    etaMonths: 68,
    accent: 'ink',
  },
  {
    id: 'g3',
    name: 'Travel Fund — Japan 2027',
    saved: 2140,
    target: 6500,
    monthlyContribution: 150,
    suggestedMonthly: 180,
    etaMonths: 26,
    accent: 'clay',
  },
];

export const subscriptions: Subscription[] = [
  { id: 's1', name: 'Spotify Family', category: 'Music', monthlyCost: 16.99, lastUsedDaysAgo: 0, lastUsedLabel: 'Used today', status: 'active', renewalDate: 'Dec 14' },
  { id: 's2', name: 'Netflix Standard', category: 'Streaming', monthlyCost: 15.49, lastUsedDaysAgo: 3, lastUsedLabel: '3 days ago', status: 'active', renewalDate: 'Dec 19' },
  { id: 's3', name: 'Adobe Creative Cloud', category: 'Creative', monthlyCost: 22.99, lastUsedDaysAgo: 96, lastUsedLabel: '96 days ago', status: 'unused', renewalDate: 'Dec 22' },
  { id: 's4', name: 'HelloFresh', category: 'Meal kits', monthlyCost: 47.99, lastUsedDaysAgo: 41, lastUsedLabel: '41 days ago', status: 'unused', renewalDate: 'Dec 27' },
  { id: 's5', name: 'iCloud+ 2TB', category: 'Storage', monthlyCost: 9.99, lastUsedDaysAgo: 1, lastUsedLabel: 'Used yesterday', status: 'active', renewalDate: 'Dec 30' },
  { id: 's6', name: 'NYT All Access', category: 'News', monthlyCost: 17.0, lastUsedDaysAgo: 12, lastUsedLabel: '12 days ago', status: 'active', renewalDate: 'Jan 2' },
  { id: 's7', name: 'Equinox Digital', category: 'Fitness', monthlyCost: 24.0, lastUsedDaysAgo: 63, lastUsedLabel: '63 days ago', status: 'unused', renewalDate: 'Jan 5' },
  { id: 's8', name: 'Strava Premium', category: 'Fitness', monthlyCost: 11.99, lastUsedDaysAgo: 5, lastUsedLabel: '5 days ago', status: 'priceIncrease', renewalDate: 'Jan 9' },
];

export const projectionDefaults = {
  monthlySavings: 1300,
  salaryIncrease: 3.5,
  investmentReturn: 6.0,
  startingBalance: 31200,
};

export function projectBalance(
  start: number,
  monthlySavings: number,
  salaryIncrease: number,
  annualReturn: number,
  years: number
): number {
  let balance = start;
  let monthly = monthlySavings;
  const r = annualReturn / 100 / 12;
  for (let m = 0; m < years * 12; m++) {
    balance = balance * (1 + r) + monthly;
    if (m > 0 && m % 12 === 0) monthly = monthly * (1 + salaryIncrease / 100);
  }
  return Math.max(0, balance);
}

export const connectedAccounts = [
  { id: 'a1', name: 'Chase Total Checking', type: 'Checking', mask: '•• 4821', status: 'Connected' },
  { id: 'a2', name: 'Chase Savings', type: 'Savings', mask: '•• 7730', status: 'Connected' },
  { id: 'a3', name: 'Amex Gold', type: 'Credit card', mask: '•• 1005', status: 'Connected' },
  { id: 'a4', name: 'Fidelity Brokerage', type: 'Investments', mask: '•• 6644', status: 'Reconnect' },
];
