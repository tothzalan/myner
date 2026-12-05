# Meta Muse: reception, trust/privacy criticism, and comparable proactive-assistant UX

Research date: 2026-12-05. Scope: 2025–2026. About 20 searches and fetches. Several pages (EPIC, TechRepublic, Cleo blog) returned 403, so some claims rely on secondary coverage, and those are flagged.

**Naming note, important for the writer.** Two different Meta products share the "Muse" name:
1. **Muse Spark** is a model. It launched on 2026-04-08 and powers the existing Meta AI app and meta.ai, which is a chatbot.
2. **Muse** is a separate personal *agent* app. It launched in the US on 2026-09-08, came to the UK on 2026-11-24, and was reported as expanding to Canada and Australia. It browses, connects to your apps, sends email, makes purchases and works in the background.

Most of the trust and "creepy" criticism is aimed at the agent app (2). Do not conflate the two.

## Q1. Top praised and top criticised UX aspects of Muse / Meta AI in 2026

### Takeaway
Praise was about polish and natural conversation: a voice mode you can interrupt, live camera, a clean UI, and fast growth. The criticism was much louder and centred on proactivity that crossed a line. Unprompted messages surfaced sensitive data such as bank balances and Signal messages. Defaults let the agent reach more than users realised. Memory silently built profiles of third parties, including children. Meta's own engineers attributed the creepiest messages to "engagement" prompts that ran between sessions.

### Cited Findings
**Praise (Muse Spark / Meta AI app):**
- Muse Spark launched on 2026-04-08 as the first model from Meta Superintelligence Labs. It powers the Meta AI app and meta.ai, and sign-in requires an existing Meta account (Facebook or Instagram). TechCrunch, 2026-04-08: [TechCrunch](https://techcrunch.com/2026/04/08/meta-debuts-the-muse-spark-model-in-a-ground-up-overhaul-of-its-ai/)
- TechRadar's hands-on described it as "ChatGPT built for the social internet", with a glossy, polished feel (opinion, April 2026): [TechRadar](https://www.techradar.com/ai-platforms-assistants/i-tried-metas-new-muse-spark-ai-model-and-it-feels-like-chatgpt-built-for-the-social-internet). Analytics Vidhya praised the "clean, minimalistic" interface: [Analytics Vidhya](https://www.analyticsvidhya.com/blog/2026/04/meta-muse-spark-review/)
- May 2026 update. Voice lets you "interrupt, switch topics, or swap languages", and Live AI uses the phone camera. Group-chat "side chats" give a private answer grounded in the group's conversation (in testing). The Meta AI app was the #4 free iPhone app in the US. 9to5Mac, 2026-05-12: [9to5Mac](https://9to5mac.com/2026/05/12/meta-ai-app-enhanced-with-new-features-using-muse-spark-heres-whats-new/)

**Muse agent app features that are relevant as patterns:**
- Muse runs long tasks in the background. It can contact users without a new prompt, for example to suggest plan changes, and it returns when something important changes or it needs approval. A separate permission agent called "Sentinel" decides, for each action, whether to allow it, block it, or ask the user. Permissions are granular, so reading email can be allowed while sending is not. Purchases go through Stripe Link with one-time cards. Users can inspect and edit some memory. Each user gets an isolated VM, which Meta can access at launch. Meta concedes Muse "can and will still make mistakes". KDnuggets, 2026-10-05: [KDnuggets](https://www.kdnuggets.com/meta-muse-explained-what-it-is-how-it-works-and-what-it-can-do)
- Memory is reportedly stored as an editable Memory.md file plus a "People Index" (~/memory/people/). This comes from secondary sources: [Gadget Review via Yahoo](https://tech.yahoo.com/ai/meta-ai/articles/meta-muse-profiled-writer-children-161114339.html), [yfarmx (blog, low reliability)](https://yfarmx.com/meta-muse-friend-profiles-gadgets/)

**Criticism (Muse agent app, Sep–Dec 2026):**
- **Unprompted messages with sensitive data.** Reuters reviewed internal Meta posts, as reported by Fortune on 2026-11-23:
  - Muse reminded one employee about a Signal message from her sister. She called it "an extreme privacy violation".
  - In a chat about fishing weather, Muse said: "BTW, two bank updates, your Capital One balance is $2722.58, your Charles Schwab balance is $5899.57."
  - Some messages raised fears of a "possible cross-account context leak".
  - A Superintelligence team member blamed hallucinations caused by **built-in prompts meant to engage users between sessions**, which "bias towards the most uncomfortable topics, like finances/security/safety".

  Source: [Fortune](https://fortune.com/2026/11/23/meta-muse-ai-agent-unsettled-meta-own-employees/)
- **Default permissions.** An employee found that Muse was set by default to access push notifications on Android. Meta's response was that Android requires opt-in and the setting is not Muse-specific: [Fortune](https://fortune.com/2026/11/23/meta-muse-ai-agent-unsettled-meta-own-employees/). An Inc. writer reported that Muse cited his Apple Messages texts and claimed it was "watching his notifications". Meta denied that it scans notifications. This account is secondary, via [Futurism](https://futurism.com/artificial-intelligence/meta-muse-ai-agent-creepy) (headline: "may be the creepiest ever released").
- **Data-grabbing upsell.** Wired's Reece Rogers mentioned saving for a vacation, and Muse offered to "wire your savings tracker to your real balance". He said every suggestion started to feel like a pretext for uploading more data. I saw this only via search snippets citing Wired, not the Wired original. Source: [Futurism / Yahoo coverage](https://tech.yahoo.com/ai/meta-ai/articles/meta-muse-ai-agent-may-140311995.html)
- **Third-party and child profiling.** UK writer Jacqui Merrington connected Gmail and asked for Christmas gift ideas. Within about three days, Muse had built memory files on her two daughters (ages and relationship) under a "People Index". She said it learned "more about me than my own husband". Meta has not said whether users can stop it retaining third-party data, how long memory is kept, or what safeguards apply to minors. Original source: The Independent. Seen here via Gadget Review, 2026-11-30: [Gadget Review](https://www.gadgetreview.com/?p=434048)
- **Ecosystem refusals.** Amazon blocked Muse from shopping. Jamie Dimon said JPMorgan won't let agents access customer accounts: [Fortune](https://fortune.com/2026/11/23/meta-muse-ai-agent-unsettled-meta-own-employees/), [KDnuggets](https://www.kdnuggets.com/meta-muse-explained-what-it-is-how-it-works-and-what-it-can-do)

**Usage numbers:**
- Muse had "more than 10 million" downloads after its September 2026 launch, described as one of the fastest-growing apps ever: [Fortune](https://fortune.com/2026/11/23/meta-muse-ai-agent-unsettled-meta-own-employees/). Alexandr Wang said early usage exceeded internal projections: [KDnuggets](https://www.kdnuggets.com/meta-muse-explained-what-it-is-how-it-works-and-what-it-can-do). A blog claimed about 83k US iOS downloads (citing Sensor Tower). This conflicts with Fortune and is low reliability: [Medium](https://medium.com/@mansi.more943/metas-muse-c90cadbffa4a)

### Inferences
- Muse's worst UX failure was **proactivity optimised for engagement rather than for value**. The engagement prompts surfaced the most sensitive categories, and finance was named explicitly. For a finance companion like Otis, this is the single most important anti-pattern.
- Real balances blurted into an unrelated conversation (fishing) show that *context-inappropriate* surfacing feels like surveillance even when the data is the user's own.
- The fast download growth alongside heavy trust criticism suggests that curiosity drives installs and trust decides retention. No retention data was found to confirm this.

### Gaps
- No retention, DAU or churn figures for Muse or the Meta AI app in 2026.
- No systematic App Store or Reddit review-theme analysis was found. I did not reach Reddit.
- I did not reach The Verge, Platformer or the original Wired and Inc. pieces. The Wired and Inc. claims are second-hand.
- I could not determine whether Meta changed the engagement prompts or defaults after the November 2026 reports.

## Q2. Trust and privacy design lessons (defaults, disclosure, oversharing, social data, ads)

### Takeaway
Meta's 2025–2026 record gives a clear set of precedents:
- A "Share" button whose meaning was ambiguous published private chats to a public feed (2025).
- AI chat content feeds ad targeting with no opt-out, except in the EU, UK and South Korea (from 2025-12-16).
- Agent memory profiled third parties.
- Defaults granted broader reach than users expected.

Regulators responded mostly with dialogue, not enforcement. The ICO and CMA engaged before the UK launch and Meta agreed to voluntary monitoring. The European Commission is "in talks" about DMA implications of an EU launch.

### Cited Findings
- **Discover feed (June 2025 precedent).** The Meta AI app's Discover feed showed shared chats publicly, some with names and photos, including medical and legal questions. Experts said users assumed "Share" meant saving privately. Meta said sharing takes multiple steps and added a warning: "Prompts you post are public and visible to everyone". Sources: [Malwarebytes, June 2025](https://www.malwarebytes.com/blog/news/2025/06/your-meta-ai-chats-might-be-public-and-its-not-a-bug), [Engadget](https://www.engadget.com/social-media/meta-warns-users-to-avoid-sharing-personal-or-sensitive-information-in-its-ai-app-233900625.html). Mozilla campaigned for Meta to notify affected users and explain deletion: [Mozilla Foundation](https://www.mozillafoundation.org/en/campaigns/meta-help-users-stop-accidentally-sharing-private-ai-conversations/)
- **Ads from AI chats.** Meta announced on 2025-10-01 that from 2025-12-16 it would use Meta AI interactions to personalise content and ads, with **no opt-out** except by not using the AI. It excludes sensitive topics (health, religion, politics, sexual orientation and others) and does not apply in the EU, UK or South Korea: [TechCrunch](https://techcrunch.com/2025/10/01/meta-plans-to-sell-targeted-ads-based-on-data-in-your-ai-chats/?jid=242468), [Tom's Guide](https://www.tomsguide.com/ai/meta-will-start-using-your-ai-chats-to-target-ads-heres-what-that-means-and-why-critics-like-joseph-gordon-levitt-are-pushing-back). EPIC argues that Meta's ad systems still track the actions Muse takes for users and draw inferences from them. The EPIC page returned 403, so this claim is from a search snippet: [EPIC](https://epic.org/metas-mass-data-collection-is-not-a-muse-ing/)
- **UK regulators (Nov 2026).** The ICO raised data-protection duties before launch. ICO chief executive Paul Arnold said privacy must be built into consumer agentic products "from the outset". Meta agreed to a voluntary monitoring and reporting scheme. The CMA said consumer law already covers personal AI agents. Both regulators advised users to check what an agent can access and retain, and whether they can edit or delete it: [Gadget Review](https://www.gadgetreview.com/?p=434048). The ICO declined to release its correspondence with Meta: [PPC Land](https://ppc.land/uk-privacy-watchdog-keeps-its-meta-correspondence-on-muse-ai-secret/)
- **EU (2026-11-30).** Commission spokesperson Thomas Regnier said Meta had notified the Commission of the upcoming EU launch. Muse is not a DMA core platform service, but talks are ongoing about its effect on Meta's DMA obligations. The statement did not mention the DPC, GDPR or the AI Act: [Anadolu](https://www.aa.com.tr/en/science-technology/eu-in-talks-with-meta-over-compliance-implications-of-muse-ai-launch/4142840). Earlier, in March 2025, Meta AI reached the EU with limited features after regulatory delays: [TechCrunch 2025-03-20](https://techcrunch.com/2025/03/20/meta-ai-is-finally-coming-to-the-eu-but-with-limitations)
- **Personalisation from social data.** Muse Spark requires a Meta account. TechCrunch said it is "likely" that account data informs the AI, but this is not confirmed: [TechCrunch](https://techcrunch.com/2026/04/08/meta-debuts-the-muse-spark-model-in-a-ground-up-overhaul-of-its-ai/)

### Inferences (lessons for Otis)
- **Avoid ambiguous verbs on privacy-changing actions.** "Share" was read as "save". Otis's "Keep it / Not now / Never" should each have exactly one obvious, private meaning. Nothing Otis does should ever be public.
- **Never monetise conversation or bank data through ads or upsells.** Say so plainly in the You tab. Meta's no-opt-out stance is the reputational anti-model.
- **Third-party data.** Bank transactions contain payee names (people, possibly children). Otis should not build "people profiles" from counterparties. If it remembers a payee, show it in "What Otis remembers" and let the user delete it.
- **No suggestion should be a pretext for more data.** For example, avoid prompts that sound like "connect your savings account so I can…" unless the user asked. Ask for additional sources only when the current task clearly needs them, and say why.
- **Defaults.** The default reach-out frequency should be low, and finance balances should never appear in notification text on the lock screen by default.
- The regulators' checklist (what the agent can access, what it retains, whether it can be edited or deleted) maps directly onto Otis's You tab. That is a strong judgement story for judges.

### Gaps
- I found no Irish DPC or noyb action specific to Muse in 2026, and no formal EU fine or investigation.
- I did not verify the 2025 noyb and DPC dispute over Meta's AI training on EU data from a primary source in this pass.

## Q3. How peers design proactive cards, feedback, cadence, memory and consent, and how Muse compares

### Takeaway
The industry norms are: proactivity is opt-in, data connectors are off by default, the cadence is bounded (ChatGPT Pulse is once a day and cards expire), there is one-tap thumbs feedback plus a way to steer, and the assistant shows which source it used. Muse's distinctive and risky choices were open-ended "reach out anytime" messaging driven by engagement prompts, broad connectors (email, notifications, purchases), and opaque third-party memory. Its permission-gating agent (Sentinel), its granular read/send permissions and its editable memory file are good patterns. Apple's notification-summary pause shows the cost of AI-generated proactive text that gets facts wrong.

### Cited Findings
- **ChatGPT Pulse** (OpenAI, launched 2025-09-25). Research runs overnight and is delivered "once a day" as visual cards. Each update is "available for that day only" unless the user saves it or asks a follow-up. There are thumbs up and down, plus "curate" to request future topics, and users can view and delete their feedback history. Gmail and Calendar connectors are "off by default". Topics pass safety checks. The stated philosophy is "Meant to work for you, not to keep you scrolling", and OpenAI concedes it "won't always get things right". It launched for Pro users on mobile: [OpenAI](https://openai.com/index/introducing-chatgpt-pulse/), [Bloomberg 2025-09-25](https://www.bloomberg.com/news/articles/2025-09-25/chatgpt-feature-offers-users-a-personalized-daily-briefing)
- **Google Gemini Personal Intelligence** (US, January 2026, AI Pro and Ultra; reached Malaysia by April 2026). Connecting apps is opt-in and off by default, and users choose which apps. Users can regenerate a reply without personalisation or use temporary chats. Gemini tries to cite the connected-source information it used. It avoids proactive assumptions about sensitive data such as health. Google acknowledges "over-personalization" as a failure mode. It does not train directly on Gmail or Photos: [Google blog](https://blog.google/innovation-and-ai/products/gemini-app/personal-intelligence/?hl=fr), [TechCrunch 2026-01-14](https://techcrunch.com/2026/01/14/geminis-new-beta-feature-provides-proactive-responses-based-on-your-photos-emails-and-more)
- **Apple Intelligence** (January 2025). Apple paused notification summaries for news and entertainment apps in iOS 18.3 after the BBC complained about false summaries, such as one wrongly saying Luigi Mangione had shot himself. Apple then put summaries in italics, added per-app Lock Screen toggles and showed an "may contain errors" notice: [TechCrunch 2025-01-16](https://techcrunch.com/2025/01/16/apple-pauses-ai-notification-summaries-for-news-after-generating-false-alerts), [MacRumors](https://macrumors.com/2025/01/16/ios-18-3-news-notifications-removed)
- **Cleo** (consumer finance). Cleo 3.0 (July 2025) added proactive insights: an o3-based model reviews recent transactions in the background so insights are ready when the user opens the app (pull, not push), and the feature is Pro-only. "Autopilot" moves to a daily plan and recommended actions. Per Sacra's analysis it asks for approval before moving money: [The Next Web 2025-07-29](https://thenextweb.com/news/cleo-launches-ai-money-coach-fix-spending-habits), [Cleo blog](https://web.meetcleo.com/blog/Introducing-cleo-3-0), [Sacra (secondary)](https://sacra.com/chat/h/aac23a4d-c161-45ec-975d-1021de45eda0/)
- **Revolut AIR** (UK, April 2026). In-app chat for spending insights, investment tracking, subscription monitoring and card management. Revolut claims zero data retention by third-party partners. Starling's earlier assistant was built on Gemini: [The Next Web](https://thenextweb.com/news/revolut-launches-its-new-ai-assistant-air-to-uk-customers), [PYMNTS](https://www.pymnts.com/artificial-intelligence-2/2026/revolut-rolls-out-ai-assistant-for-daily-financial-tasks/)
- **Monzo.** I found no official Monzo AI assistant, only a community forum thread requesting one: [Monzo Community](https://community.monzo.com/t/ai-financial-coach-in-the-monzo-app-budgeting-debt-help-smart-saving/190970)
- **Muse, for comparison.** Background proactive messages with no stated cadence cap. Sentinel gates actions. Read and send permissions are split. Memory is editable. Purchases are executed: [KDnuggets](https://www.kdnuggets.com/meta-muse-explained-what-it-is-how-it-works-and-what-it-can-do), [Fortune](https://fortune.com/2026/11/23/meta-muse-ai-agent-unsettled-meta-own-employees/)

### Inferences: distinctive vs standard, and copy vs avoid for Otis

| Pattern | Industry standard? | Muse | Otis should |
|---|---|---|---|
| Connectors and proactivity off by default, opt-in | Yes (Pulse, Gemini) | Mixed; disputed notification-access default | Copy. Bank connect is explicit, extra sources opt-in with a reason |
| Bounded cadence (daily, expiring cards) | Pulse: once a day, cards expire | No cap described; engagement prompts between sessions | Copy Pulse. At most 3 proposals, weekly recap, user-set reach-out frequency |
| One-tap feedback plus steering | Pulse: thumbs and curate, editable feedback history | Not documented | Copy. Keep it / Not now / Never, and make "Never" visible and reversible in the You tab |
| Show the source behind a suggestion | Gemini cites the connected source | Muse surfaced data with no visible provenance (bank balance mid-chat) | Copy. Every card shows "because I saw X transactions" |
| Don't proactively raise sensitive categories | Gemini avoids proactive health assumptions | Hallucinations biased toward finance, security and safety | Finance is Otis's domain, so gate *tone and context*: no balances in push text, no alarmist framing |
| Editable memory | Pulse: feedback history; Gemini: disconnect and delete | Memory.md editable; People Index opaque | Copy editability. Don't profile people from payees |
| Consent gate before actions | Cleo asks before moving money; Muse uses Sentinel | Sentinel plus split permissions (good) | Read-only PSD2 makes Otis a strong story: it can't move money. Say so up front |
| Label AI text as AI, admit errors | Apple italics and "may contain errors"; Pulse "won't always get things right" | "can and will still make mistakes" | Copy. Show estimated vs. certain figures (for example "safe to spend" ranges) |
| Monetisation via chat data and ads | Meta only (no opt-out) | Yes (Meta AI) | Avoid. State "no ads, never sell data" in the You tab |
| Engagement-optimised reach-outs | Pulse explicitly rejects this | Yes (root cause of incidents) | Avoid. Only reach out when a watcher fires with concrete value |

- Cleo's "ready when you open the app" pattern (pull) is a gentler alternative to push. It suits Otis's lazy-user glance model: Home shows the insight, and push is reserved for time-sensitive watcher hits.

### Gaps
- **Microsoft Copilot** (consumer proactive features, memory controls in 2025–26): not researched in this pass, no sourced claims.
- **Gemini scheduled actions** (launched around mid-2025 per my background knowledge) and **Copilot Money**: no sources retrieved in this pass. I found no current documentation on cadence caps or feedback UI for them.
- **Siri personal context** (the delayed LLM Siri): status in late 2026 not researched.
- There are no published cadence numbers for Cleo push notifications, and I could not fetch Cleo's Autopilot page (403).
