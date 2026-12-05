import { useState, useEffect } from 'react';
import { TabBar, TabId } from '@/components/TabBar';
import { HomeScreen } from '@/screens/HomeScreen';
import { InsightsScreen } from '@/screens/InsightsScreen';
import { GoalsScreen } from '@/screens/GoalsScreen';
import { SubscriptionsScreen } from '@/screens/SubscriptionsScreen';
import { ProjectionScreen } from '@/screens/ProjectionScreen';
import { ProfileScreen } from '@/screens/ProfileScreen';
import { ChatScreen } from '@/screens/ChatScreen';

export default function App() {
  const [tab, setTab] = useState<TabId>('home');
  const [showProjection, setShowProjection] = useState(false);

  const navigate = (t: TabId) => {
    showProjection && setShowProjection(false);
    setTab(t);
  };

  useEffect(() => {
    const textSize = localStorage.getItem('futureme-text-size') || 'normal';
    const highContrast = localStorage.getItem('futureme-high-contrast') === 'true';
    const theme = localStorage.getItem('futureme-theme') || 'original';
    const darkMode = localStorage.getItem('futureme-dark-mode') === 'true';
    document.documentElement.dataset.textSize = textSize;
    document.documentElement.dataset.highContrast = String(highContrast);
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.darkMode = String(darkMode);
  }, []);

  useEffect(() => {
    document.getElementById('screen-scroll')?.scrollTo({ top: 0, behavior: 'auto' });
  }, [tab, showProjection]);

  useEffect(() => {
    const updateOrientation = () => {
      const landscape = window.innerWidth >= window.innerHeight;
      document.documentElement.dataset.orientation = landscape ? 'landscape' : 'portrait';
    };

    updateOrientation();
    window.addEventListener('resize', updateOrientation);
    window.addEventListener('orientationchange', updateOrientation);

    return () => {
      window.removeEventListener('resize', updateOrientation);
      window.removeEventListener('orientationchange', updateOrientation);
    };
  }, []);

  const screen = showProjection ? (
    <ProjectionScreen />
  ) : (
    <>
      {tab === 'home' && <HomeScreen onNavigate={(t) => setTab(t)} />}
      {tab === 'insights' && <InsightsScreen />}
      {tab === 'goals' && <GoalsScreen />}
      {tab === 'subscriptions' && <SubscriptionsScreen />}
      {tab === 'chat' && <ChatScreen />}
      {tab === 'profile' && <ProfileScreen onNavigate={setTab} />}
    </>
  );

  return (
    <div className="app-shell min-h-screen flex items-center justify-center md:py-8">
      <div className="app-frame w-full max-w-[400px] h-screen md:h-[844px] md:rounded-[44px] md:border-[10px] md:border-[#1c1c1e] md:shadow-2xl overflow-hidden relative bg-canvas md:my-4">
        {/* Status bar */}
        <div className="absolute top-0 inset-x-0 z-20 h-11 flex items-center justify-between px-7 pt-2 pointer-events-none">
          <span className="text-[13px] font-semibold text-ink">9:41</span>
          <div className="flex items-center gap-1.5 text-ink">
            {/* signal */}
            <svg width="17" height="11" viewBox="0 0 17 11" fill="currentColor"><rect x="0" y="7" width="3" height="4" rx="1"/><rect x="4.5" y="5" width="3" height="6" rx="1"/><rect x="9" y="2.5" width="3" height="8.5" rx="1"/><rect x="13.5" y="0" width="3" height="11" rx="1"/></svg>
            {/* wifi */}
            <svg width="16" height="11" viewBox="0 0 16 12" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"><path d="M1.5 4.5C3.3 2.9 5.5 2 8 2s4.7.9 6.5 2.5"/><path d="M3.8 7C5 5.9 6.4 5.3 8 5.3s3 .6 4.2 1.7"/><circle cx="8" cy="9.8" r="1.2" fill="currentColor" stroke="none"/></svg>
            {/* battery */}
            <svg width="25" height="12" viewBox="0 0 25 12"><rect x="0.5" y="0.5" width="21" height="11" rx="3.5" fill="none" stroke="currentColor" opacity="0.4"/><rect x="2" y="2" width="15" height="8" rx="2" fill="currentColor"/><path d="M23 4v4c1-.3 1.6-1 1.6-2S24 4.3 23 4z" fill="currentColor" opacity="0.4"/></svg>
          </div>
        </div>

        {/* Scrollable screen content */}
        <div key={showProjection ? 'projection' : tab} id="screen-scroll" className="landscape-content absolute inset-x-0 top-0 bottom-[76px] md:bottom-[76px] overflow-y-auto no-scrollbar pt-6 animate-fadeUp">
          {screen}
        </div>

        {/* Projection entry button */}
        {!showProjection && (
          <button
            onClick={() => setShowProjection(true)}
            className="projection-button fixed bottom-[84px] right-4 z-[70] flex items-center gap-1.5 rounded-full bg-ink text-canvas pl-4 pr-5 py-3 shadow-raise text-[14px] font-semibold active:scale-95 transition-transform"
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d="M2 13V9M6 13V6M10 13V8M14 13V3" />
            </svg>
            Projection
          </button>
        )}

        <TabBar active={tab} onChange={navigate} />

        {/* Projection close */}
        {showProjection && (
          <button
            onClick={() => setShowProjection(false)}
            className="projection-button fixed bottom-[84px] right-4 z-[70] flex items-center gap-1.5 rounded-full bg-ink text-canvas pl-4 pr-5 py-3 shadow-raise text-[14px] font-semibold active:scale-95 transition-transform"
          >
            Back to Home
          </button>
        )}
      </div>
    </div>
  );
}
