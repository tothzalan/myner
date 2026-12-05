import { useState } from 'react';
import { StatusBar } from 'expo-status-bar';
import {
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';

type Tab = 'home' | 'insights' | 'chat' | 'profile';

const colors = {
  canvas: '#F5F7F3',
  surface: '#FFFFFF',
  ink: '#1F2A24',
  muted: '#77827B',
  sage: '#5F8A62',
  sageLight: '#E8F0E7',
  line: '#E5E9E4',
};

function Card({ children, style }: { children: React.ReactNode; style?: object }) {
  return <View style={[styles.card, style]}>{children}</View>;
}

function Header({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <View style={styles.header}>
      <Text style={styles.title}>{title}</Text>
      {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
    </View>
  );
}

function HomeScreen({ openProjection }: { openProjection: () => void }) {
  return (
    <ScrollView contentContainerStyle={styles.screenContent}>
      <Header title="Good morning, Alex" subtitle="Here is your financial snapshot" />

      <Card>
        <Text style={styles.label}>Safe to spend</Text>
        <Text style={styles.heroAmount}>$1,240</Text>
        <Text style={styles.helper}>Until your next paycheck</Text>
      </Card>

      <Text style={styles.sectionTitle}>Smart saving</Text>
      <Card>
        <Text style={styles.bigAmount}>Save $43 today</Text>
        <Text style={styles.helper}>Aim for $1,290 this month</Text>
        <View style={styles.progressTrack}>
          <View style={[styles.progressFill, { width: '62%' }]} />
        </View>
        <Text style={styles.progressLabel}>62% of monthly saving target</Text>
      </Card>

      <Text style={styles.sectionTitle}>Monthly spending</Text>
      <Card>
        <View style={styles.row}>
          <Text style={styles.label}>Spent</Text>
          <Text style={styles.amount}>$3,482 / $3,900</Text>
        </View>
        <View style={styles.progressTrack}>
          <View style={[styles.progressFill, { width: '89%' }]} />
        </View>
        <View style={styles.categoryRow}><Text style={styles.categoryName}>Housing</Text><Text style={styles.categoryAmount}>$2,014</Text></View>
        <View style={styles.categoryRow}><Text style={styles.categoryName}>Food</Text><Text style={styles.categoryAmount}>$733</Text></View>
        <View style={styles.categoryRow}><Text style={styles.categoryName}>Transport</Text><Text style={styles.categoryAmount}>$158</Text></View>
        <View style={styles.categoryRow}><Text style={styles.categoryName}>Other</Text><Text style={styles.categoryAmount}>$577</Text></View>
      </Card>

      <Pressable style={styles.secondaryButton} onPress={openProjection}>
        <Text style={styles.secondaryButtonText}>Open future projection</Text>
      </Pressable>
    </ScrollView>
  );
}

function InsightsScreen() {
  return (
    <ScrollView contentContainerStyle={styles.screenContent}>
      <Header title="Insights" subtitle="Observations from your last 90 days" />
      <Card>
        <Text style={styles.label}>Combined opportunity</Text>
        <Text style={styles.heroAmount}>$1,884 / year</Text>
      </Card>
      <Text style={styles.sectionTitle}>Worth attention</Text>
      <Card>
        <Text style={styles.cardTitle}>Food delivery is 24% above typical</Text>
        <Text style={styles.body}>You spend about $247 per month. Cutting back to three orders could save $52 monthly.</Text>
        <Text style={styles.impact}>+$624 estimated yearly impact</Text>
      </Card>
      <Card>
        <Text style={styles.cardTitle}>Unused subscriptions</Text>
        <Text style={styles.body}>A few subscriptions look inactive. Reviewing them could save approximately $18 monthly.</Text>
        <Text style={styles.impact}>+$216 estimated yearly impact</Text>
      </Card>
    </ScrollView>
  );
}

function ChatScreen() {
  const [message, setMessage] = useState('');
  const [answer, setAnswer] = useState('Hi Alex. You have $1,240 safe to spend. Ask me about a purchase, savings, or bills.');

  const ask = () => {
    const match = message.match(/\$?(\d+(?:\.\d{1,2})?)/);
    if (match) {
      const amount = Number(match[1]);
      const hours = amount / 45;
      setAnswer(`A $${amount.toLocaleString()} purchase would leave $${Math.max(0, 1240 - amount).toLocaleString()} safe to spend. At about $45/hour, that is ${hours.toFixed(1)} work hours.`);
    } else {
      setAnswer('You are currently $418 under your monthly budget, with $1,240 safe to spend. I recommend saving $43 today.');
    }
    setMessage('');
  };

  return (
    <View style={styles.chatContainer}>
      <Header title="FutureMe AI" subtitle="Personal finance assistant" />
      <ScrollView contentContainerStyle={styles.chatMessages}>
        <View style={styles.assistantBubble}><Text style={styles.bubbleText}>{answer}</Text></View>
      </ScrollView>
      <View style={styles.chatInputRow}>
        <TextInput
          value={message}
          onChangeText={setMessage}
          placeholder="Ask about your finances..."
          placeholderTextColor={colors.muted}
          style={styles.chatInput}
        />
        <Pressable style={styles.sendButton} onPress={ask}><Text style={styles.sendText}>Send</Text></Pressable>
      </View>
    </View>
  );
}

function ProfileScreen() {
  const [darkMode, setDarkMode] = useState(false);
  const [largeText, setLargeText] = useState(false);

  return (
    <ScrollView contentContainerStyle={styles.screenContent}>
      <Header title="Profile" />
      <Card>
        <Text style={styles.cardTitle}>Alex Morgan</Text>
        <Text style={styles.helper}>alex.morgan@me.com</Text>
      </Card>

      <Text style={styles.sectionTitle}>Planning</Text>
      <Card>
        <Text style={styles.profileRow}>Savings goals</Text>
        <View style={styles.divider} />
        <Text style={styles.profileRow}>Bills & subscriptions</Text>
      </Card>

      <Text style={styles.sectionTitle}>Accessibility</Text>
      <Card>
        <Pressable style={styles.toggleRow} onPress={() => setLargeText(!largeText)}>
          <View><Text style={styles.cardTitle}>Large text</Text><Text style={styles.helper}>{largeText ? 'Enabled' : 'Disabled'}</Text></View>
          <View style={[styles.toggle, largeText && styles.toggleOn]}><View style={[styles.toggleKnob, largeText && styles.toggleKnobOn]} /></View>
        </Pressable>
        <View style={styles.divider} />
        <Pressable style={styles.toggleRow} onPress={() => setDarkMode(!darkMode)}>
          <View><Text style={styles.cardTitle}>Dark mode</Text><Text style={styles.helper}>{darkMode ? 'Enabled' : 'Disabled'}</Text></View>
          <View style={[styles.toggle, darkMode && styles.toggleOn]}><View style={[styles.toggleKnob, darkMode && styles.toggleKnobOn]} /></View>
        </Pressable>
      </Card>
    </ScrollView>
  );
}

function ProjectionScreen({ close }: { close: () => void }) {
  return (
    <ScrollView contentContainerStyle={styles.screenContent}>
      <Header title="Future Projection" subtitle="10-year balance estimate" />
      <Card>
        <Text style={styles.label}>Projected in 10 years</Text>
        <Text style={styles.heroAmount}>$312,480</Text>
        <View style={styles.columnChart}>
          {[38, 48, 58, 69, 78, 92].map((height, index) => (
            <View key={index} style={styles.columnWrap}>
              <View style={[styles.column, { height }]} />
              <Text style={styles.columnLabel}>Y{index * 2}</Text>
            </View>
          ))}
        </View>
      </Card>
      <Pressable style={styles.secondaryButton} onPress={close}><Text style={styles.secondaryButtonText}>Back to Home</Text></Pressable>
    </ScrollView>
  );
}

export default function App() {
  const [tab, setTab] = useState<Tab>('home');
  const [projection, setProjection] = useState(false);

  const tabs: { id: Tab; label: string }[] = [
    { id: 'home', label: 'Home' },
    { id: 'insights', label: 'Insights' },
    { id: 'chat', label: 'Ask AI' },
    { id: 'profile', label: 'Profile' },
  ];

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="dark" />
      <View style={styles.app}>
        {projection ? <ProjectionScreen close={() => setProjection(false)} /> : (
          tab === 'home' ? <HomeScreen openProjection={() => setProjection(true)} /> :
          tab === 'insights' ? <InsightsScreen /> :
          tab === 'chat' ? <ChatScreen /> :
          <ProfileScreen />
        )}

        {!projection ? (
          <View style={styles.tabBar}>
            {tabs.map((item) => (
              <Pressable key={item.id} style={styles.tabItem} onPress={() => setTab(item.id)}>
                <Text style={[styles.tabLabel, tab === item.id && styles.tabLabelActive]}>{item.label}</Text>
              </Pressable>
            ))}
          </View>
        ) : null}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: colors.canvas },
  app: { flex: 1, backgroundColor: colors.canvas },
  screenContent: { paddingHorizontal: 20, paddingTop: 18, paddingBottom: 110 },
  header: { marginBottom: 16 },
  title: { color: colors.ink, fontSize: 26, fontWeight: '700' },
  subtitle: { color: colors.muted, fontSize: 14, marginTop: 4 },
  sectionTitle: { color: colors.ink, fontSize: 13, fontWeight: '700', marginTop: 22, marginBottom: 8 },
  card: { backgroundColor: colors.surface, borderRadius: 18, borderWidth: 1, borderColor: colors.line, padding: 18, marginBottom: 12 },
  label: { color: colors.muted, fontSize: 13 },
  helper: { color: colors.muted, fontSize: 13, marginTop: 4 },
  heroAmount: { color: colors.ink, fontSize: 34, fontWeight: '700', marginTop: 4 },
  bigAmount: { color: colors.ink, fontSize: 22, fontWeight: '700' },
  amount: { color: colors.ink, fontSize: 14, fontWeight: '700' },
  cardTitle: { color: colors.ink, fontSize: 16, fontWeight: '700' },
  body: { color: '#4B5851', fontSize: 14, lineHeight: 21, marginTop: 8 },
  impact: { color: colors.sage, fontSize: 13, fontWeight: '700', marginTop: 12 },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  progressTrack: { height: 8, backgroundColor: colors.sageLight, borderRadius: 8, marginTop: 14, overflow: 'hidden' },
  progressFill: { height: '100%', backgroundColor: colors.sage, borderRadius: 8 },
  progressLabel: { color: colors.muted, fontSize: 12, marginTop: 7 },
  categoryRow: { flexDirection: 'row', justifyContent: 'space-between', paddingTop: 12 },
  categoryName: { color: '#4B5851', fontSize: 13 },
  categoryAmount: { color: colors.ink, fontSize: 13, fontWeight: '700' },
  secondaryButton: { height: 48, borderRadius: 14, backgroundColor: colors.ink, alignItems: 'center', justifyContent: 'center', marginTop: 8 },
  secondaryButtonText: { color: '#FFFFFF', fontSize: 15, fontWeight: '700' },
  chatContainer: { flex: 1 },
  chatMessages: { flexGrow: 1, padding: 20, justifyContent: 'flex-end' },
  assistantBubble: { maxWidth: '88%', backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line, borderRadius: 18, borderBottomLeftRadius: 4, padding: 14 },
  bubbleText: { color: colors.ink, fontSize: 14, lineHeight: 20 },
  chatInputRow: { flexDirection: 'row', gap: 8, padding: 12, borderTopWidth: 1, borderTopColor: colors.line, backgroundColor: colors.surface },
  chatInput: { flex: 1, height: 46, backgroundColor: colors.canvas, borderRadius: 12, paddingHorizontal: 14, color: colors.ink },
  sendButton: { width: 68, height: 46, borderRadius: 12, backgroundColor: colors.ink, alignItems: 'center', justifyContent: 'center' },
  sendText: { color: '#FFFFFF', fontWeight: '700' },
  profileRow: { color: colors.ink, fontSize: 15, fontWeight: '600', paddingVertical: 12 },
  divider: { height: 1, backgroundColor: colors.line },
  toggleRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingVertical: 6 },
  toggle: { width: 46, height: 28, borderRadius: 14, backgroundColor: '#C7CEC9', padding: 3 },
  toggleOn: { backgroundColor: colors.sage },
  toggleKnob: { width: 22, height: 22, borderRadius: 11, backgroundColor: '#FFFFFF' },
  toggleKnobOn: { transform: [{ translateX: 18 }] },
  columnChart: { height: 145, flexDirection: 'row', alignItems: 'flex-end', justifyContent: 'space-around', marginTop: 18, borderBottomWidth: 1, borderBottomColor: colors.line },
  columnWrap: { alignItems: 'center', flex: 1 },
  column: { width: 18, backgroundColor: colors.sage, borderTopLeftRadius: 5, borderTopRightRadius: 5 },
  columnLabel: { color: colors.muted, fontSize: 9, marginTop: 4 },
  tabBar: { position: 'absolute', bottom: 0, left: 0, right: 0, height: 76, flexDirection: 'row', backgroundColor: colors.surface, borderTopWidth: 1, borderTopColor: colors.line },
  tabItem: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  tabLabel: { color: '#AAB2AD', fontSize: 12, fontWeight: '600' },
  tabLabelActive: { color: colors.sage },
});
