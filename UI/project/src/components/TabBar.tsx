import { Home, ChartPie, User, MessageCircle } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

export type TabId = 'home' | 'insights' | 'goals' | 'subscriptions' | 'chat' | 'profile';

const tabs: { id: TabId; label: string; icon: LucideIcon }[] = [
	{ id: 'home', label: 'Home', icon: Home },
	{ id: 'insights', label: 'Insights', icon: ChartPie },
	{ id: 'chat', label: 'Ask AI', icon: MessageCircle },
	{ id: 'profile', label: 'Profile', icon: User },
];

export function TabBar({ active, onChange }: { active: TabId; onChange: (t: TabId) => void }) {
	return (
		<div className="landscape-tab-bar fixed bottom-0 left-0 z-[60] w-screen h-[76px] bg-surface/95 backdrop-blur border-t border-line">
			<div className="flex items-stretch h-full pb-[calc(16px+env(safe-area-inset-bottom))] px-1 pt-1">
				{tabs.map(({ id, label, icon: Icon }) => {
					const isActive = active === id;
					return (
						<button
							key={id}
							onClick={() => onChange(id)}
							className="flex-1 flex flex-col items-center justify-center gap-1 pt-2 active:opacity-60 transition-opacity"
						>
							<Icon
								size={22}
								strokeWidth={isActive ? 2 : 1.6}
								className={isActive ? 'text-sage-600' : 'text-ink-faint'}
							/>
							<span
								className={`text-[10px] font-medium ${
									isActive ? 'text-sage-700' : 'text-ink-faint'
								}`}
							>
								{label}
							</span>
						</button>
					);
				})}
			</div>
		</div>
	);
}
