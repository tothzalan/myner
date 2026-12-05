import { useEffect, useRef, useState } from 'react';
import { Send, Sparkles, User } from 'lucide-react';
import { overview, savingsProgress, upcomingBills, spendingByCategory, savingsOpportunities } from '@/data';

 type Message = {
  id: number;
  role: 'assistant' | 'user';
  text: string;
};

const questions = [
  'Can I afford a $300 purchase?',
  'How can I save more?',
  'What bills are coming up?',
];

function createAnswer(question: string) {
  const normalized = question.toLowerCase();

  if (normalized.includes('afford') || normalized.includes('purchase') || normalized.includes('buy') || normalized.includes('spend')) {
    const amountMatch = question.match(/\$\s*(\d+(?:\.\d{1,2})?)/);
    const purchaseAmount = amountMatch ? Number(amountMatch[1]) : 300;
    const hourlyNetRate = overview.monthlySalary / 160;
    const workHours = purchaseAmount / hourlyNetRate;
    const fullHours = Math.floor(workHours);
    const remainingMinutes = Math.round((workHours - fullHours) * 60);
    const timeNeeded = fullHours > 0
      ? `${fullHours} hour${fullHours === 1 ? '' : 's'}${remainingMinutes ? ` ${remainingMinutes} minutes` : ''}`
      : `${remainingMinutes} minutes`;

    return `You have $${overview.safeToSpend.toLocaleString()} in safe-to-spend for this period. A $${purchaseAmount.toLocaleString()} purchase would leave about $${Math.max(0, overview.safeToSpend - purchaseAmount).toLocaleString()}, so I’d only approve it if it comes from wants—not rent, bills, or savings.\n\nAt an estimated $${hourlyNetRate.toFixed(2)}/hour from your $${overview.monthlySalary.toLocaleString()} monthly income, this purchase costs about ${timeNeeded} of work.`;
  }

  if (normalized.includes('save') || normalized.includes('saving') || normalized.includes('emergency')) {
    const topOpportunity = [...savingsOpportunities].sort((a, b) => b.monthly - a.monthly)[0];
    const remaining = savingsProgress.target - savingsProgress.saved;
    return `Your emergency fund has $${savingsProgress.saved.toLocaleString()} saved, with $${remaining.toLocaleString()} left to reach your goal.\n\nThe strongest quick win is “${topOpportunity.title},” potentially saving about $${topOpportunity.monthly}/month. Together, the listed opportunities could save $${savingsOpportunities.reduce((sum, item) => sum + item.monthly, 0)}/month.`;
  }

  if (normalized.includes('bill') || normalized.includes('rent') || normalized.includes('subscription')) {
    const nextBills = upcomingBills.slice(0, 3);
    return `Your next few bills are: ${nextBills.map((bill) => `${bill.name} — $${bill.amount.toFixed(2)} (${bill.dueDate})`).join('; ')}.`;
  }

  if (normalized.includes('budget') || normalized.includes('category') || normalized.includes('overspend')) {
    const overBudget = spendingByCategory.filter((category) => category.amount > category.budget);
    return `The categories currently over budget are ${overBudget.map((category) => `${category.name} ($${category.amount - category.budget} over)`).join(' and ')}. Your monthly spending is $${overview.monthlySpend.toLocaleString()} of a $${overview.monthlyBudget.toLocaleString()} budget.`;
  }

  return `Here’s a quick view of your finances: your net worth is $${overview.netWorth.toLocaleString()}, monthly income is $${overview.monthlySalary.toLocaleString()}, and spending is $${overview.monthlySpend.toLocaleString()} against a $${overview.monthlyBudget.toLocaleString()} budget.\n\nAsk me about an upcoming purchase, saving more, bills, or budget categories.`;
}

export function ChatScreen() {
  const [messages, setMessages] = useState<Message[]>([
    {
      id: 1,
      role: 'assistant',
      text: `Hi Alex, I’m your finance assistant. I can explain your spending, help you plan a purchase, or find ways to save more.`,
    },
  ]);
  const [draft, setDraft] = useState('');
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const sendMessage = (text: string) => {
    const clean = text.trim();
    if (!clean) return;

    setMessages((current) => [
      ...current,
      { id: Date.now(), role: 'user', text: clean },
      { id: Date.now() + 1, role: 'assistant', text: createAnswer(clean) },
    ]);
    setDraft('');
  };

  return (
    <div className="h-full flex flex-col pb-[76px]">
      <div className="px-5 pt-8 pb-3 flex items-center gap-3 border-b border-line bg-surface/95">
        <div className="w-10 h-10 rounded-full bg-sage-100 flex items-center justify-center">
          <Sparkles size={18} className="text-sage-700" />
        </div>
        <div>
          <h1 className="text-[20px] font-semibold text-ink">FutureMe AI</h1>
          <p className="text-[12px] text-sage-600">Your personal finance assistant</p>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto no-scrollbar px-4 py-4 space-y-3">
        {messages.length === 1 && (
          <div className="grid grid-cols-1 gap-2 mb-4">
            {questions.map((question) => (
              <button
                key={question}
                onClick={() => sendMessage(question)}
                className="text-left rounded-xl border border-line bg-surface px-3.5 py-3 text-[13px] font-medium text-ink active:bg-canvas"
              >
                {question}
              </button>
            ))}
          </div>
        )}

        {messages.map((message) => (
          <div key={message.id} className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            {message.role === 'assistant' && (
              <div className="w-7 h-7 mr-2 rounded-full bg-sage-100 flex items-center justify-center shrink-0 mt-1">
                <Sparkles size={13} className="text-sage-700" />
              </div>
            )}
            <div
              className={`chat-message max-w-[82%] rounded-2xl px-3.5 py-3 text-[13px] leading-relaxed whitespace-pre-line ${
                message.role === 'user'
                  ? 'bg-ink text-canvas rounded-br-md'
                  : 'bg-surface border border-line text-ink rounded-bl-md'
              }`}
            >
              {message.text}
            </div>
            {message.role === 'user' && (
              <div className="w-7 h-7 ml-2 rounded-full bg-sage-50 flex items-center justify-center shrink-0 mt-1">
                <User size={13} className="text-ink-soft" />
              </div>
            )}
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          sendMessage(draft);
        }}
        className="flex gap-2 px-4 py-3 border-t border-line bg-surface"
      >
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Ask about your finances..."
          className="min-w-0 flex-1 rounded-xl border border-line bg-canvas px-3.5 py-2.5 text-[14px] text-ink outline-none focus:border-sage-400"
          aria-label="Message your finance assistant"
        />
        <button
          type="submit"
          disabled={!draft.trim()}
          className="w-11 h-11 rounded-xl bg-ink text-canvas flex items-center justify-center disabled:opacity-40"
          aria-label="Send message"
        >
          <Send size={17} />
        </button>
      </form>
    </div>
  );
}
