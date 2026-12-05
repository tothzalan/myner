# Meta "Muse" consumer assistant UX: onboarding, memory and personalisation, chat vs non-chat surfaces

Research date: 2026-12-05. Evidence labels: **[Official]** = Meta newsroom or product page; **[Reviewer]** = hands-on journalist or newsletter; **[Secondary]** = blog or aggregator summary, lower confidence; **[Earlier]** = 2025 Meta AI app baseline.

**"Muse" means two things, and they need to be kept apart:**
1. **Muse Spark** (launched 2026-04-08) is a *model* from Meta Superintelligence Labs. It powers the existing **Meta AI app**, meta.ai, and Meta AI inside WhatsApp, Instagram, Facebook, Messenger and the glasses. — [Meta newsroom, Apr 8 2026, updated May 12 2026](https://about.fb.com/news/2026/04/introducing-muse-spark-meta-superintelligence-labs-first-model-built-to-prioritize-people/)
2. **Muse** (launched 2026-09-08) is a separate *personal agent app* (iOS, Android, muse.ai, and inside WhatsApp). It has a mascot called Jolly, plus a feed, Ideas, Goals and approvals. — [Meta newsroom, Sep 8 2026, updated Nov 10 2026](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/)

Later models in the family include Muse Wonder (2026-10-12), and an "Active Memory" update shipped on 2026-11-06 ([i-SCOOP, Nov 7 2026](https://www.i-scoop.eu/meta-ai-active-memory/)). The **Muse agent app** is the part most relevant to Otis: it is proactive, builds goals and tasks, asks for approvals, and has a mascot.

**Source quality caveat:** I found no Verge, TechCrunch or Wired hands-on for the Muse agent app. Fortune, AP (via PBS) and Lenny's Newsletter are the strongest non-Meta sources. Many 2026 search hits are SEO blogs (shipwithmuse.live, futuretweets, agentpedia, crescitaly), and I left them out or flagged them.

## Onboarding and first run

### Takeaway
Muse's onboarding is conversational and short, not a settings wizard. It asks your name, lets you name the agent, uses Facebook and Instagram (connected by default) to build a starter profile, then asks you to connect email and calendar. Meta's VP of product says publicly that *activation* is the main unsolved problem: users freeze at a blank prompt. Their fix is "starter packs" in an Ideas tab, each beginning with "let's do it" so the agent builds something right away, with tiered onboarding by acquisition source to follow. I found no screen-by-screen walkthrough. Details are reconstructed from several sources.

### Cited Findings
**Muse agent app (Sep–Nov 2026)**
- [Official] "Anyone can use it out of the box, no technical experience required." Talking to it "works just like messaging another person, in the Muse app or directly in WhatsApp." It is US-only at launch, 18+, free with subscription tiers. — [Meta newsroom, Sep 8 2026](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/); [PBS/AP](https://www.pbs.org/newshour/nation/meta-launches-personal-ai-agent-muse-to-help-with-everyday-tasks)
- [Reviewer-ish, Sep 12 2026] Muse "starts with no prior knowledge, asks for your name, and lets you name the agent." It then prompts you to connect accounts. "In testing, Facebook and Instagram were already connected by default," and Muse used them to build an initial profile. Gmail and calendar come next, for deeper help. Setup took "a handful of conversational exchanges rather than a settings menu." — [MindStudio blog, Sep 12 2026](https://www.mindstudio.ai/blog/meta-muse-ai-agent)
- [Reviewer, Sep 21 2026] Claire Vo (Lenny's "How I AI") did onboarding, calendar setup and email ingestion in one session "with no friction." Muse asks for access *when it becomes relevant*, not with constant upfront prompts. After reading her email to build a family profile, it **summarised what it had learned and asked before using it**. — [Lenny's Newsletter, Sep 21 2026](https://lennysnewsletter.com/p/how-i-ai-metas-muse-review-how-warp)
- [Reviewer/podcast, reported Nov 15 2026] Mona Sarantakos (VP Product, MSL) on Lenny's Podcast:
  - "Activation" is the top problem, not features.
  - Common objection: "why do I need another chatbot."
  - **Blank-prompt freeze:** new users type "what's the weather" or "hi."
  - Later cohorts don't know what an agent is.
  - **Ideas tab starter packs:** each offers a scheduled notification, a dashboard or a task, begins with "let's do it," and lets the agent build something immediately. Sarantakos admits this is "still hard."
  - Meta is moving to **tiered onboarding by acquisition source and assumed prior exposure**.
  - Word of mouth (seeing a power user's phone) beat an ad campaign featuring Jolly.
  — [BigGo Finance summary of Lenny's Podcast, Nov 15 2026](https://finance.biggo.com/news/443c7c91dcb38529); episode page: [Lenny's Newsletter](https://www.lennysnewsletter.com/p/metas-muse-how-we-launched-the-most)
- [Reviewer/podcast via BigGo] First run: **Jolly is asleep when the app opens and wakes up.** "Jolly stays" was decided about a week before launch, after Zuckerberg argued to keep it. Jolly began as a placeholder avatar. — [BigGo](https://finance.biggo.com/news/443c7c91dcb38529); [Lenny episode outline](https://www.lennysnewsletter.com/p/metas-muse-how-we-launched-the-most)
- [Secondary, unverified] The setup wizard reportedly covers agent display name, preferences and "permission boundaries." Launch connectors reportedly include Gmail, Google Calendar, Outlook, Plaid, Stripe Link, OpenTable and Ticketmaster. — search-result summaries of blogs (shipwithmuse.live, futuretweets.com). Treat as low confidence.
- [Reviewer/press, Reuters via GB News] On Android, Muse was reportedly set up with **notification access on by default**. Meta says Muse accesses other apps only via permissions users explicitly grant. — [GB News citing Reuters](https://www.gbnews.com/tech/muse-ai-agent-meta-staff-complaints-reuters-investigation)
- [Secondary] Muse reached #1 in the US App Store about 10 days after launch, with roughly 730k downloads (Sensor Tower, as reported by a blog). — search summary. The Lenny episode also calls it #1 in the App Store ([Lenny](https://www.lennysnewsletter.com/p/metas-muse-how-we-launched-the-most)).

**Meta AI app (Muse Spark era, Apr–May 2026)**
- [Official] The app and meta.ai got "a new look" with Muse Spark, plus Instant and Thinking mode switching. The post gives no onboarding details. — [Meta newsroom, Apr 8 2026](https://about.fb.com/news/2026/04/introducing-muse-spark-meta-superintelligence-labs-first-model-built-to-prioritize-people/)
- [Earlier, Official, Apr 2025] The Meta AI app offered conversation starters on home. Personalisation draws on the Facebook and Instagram profiles in the same Accounts Center (US and Canada only). — [Meta newsroom, Apr 29 2025](https://about.fb.com/news/2025/04/introducing-meta-ai-app-new-way-access-ai-assistant/)

### Inferences
- Even with Meta's own social graph pre-connected, the blank prompt was the failure mode. **Otis should never open on an empty chat.** Bank connect, then an immediate, pre-computed "glance" plus one to three proposals, is the equivalent of Meta's "let's do it" starter packs, but better, because the value is computed rather than suggested.
- The "summarise what I learned → ask before using it" step maps directly to the end of Otis onboarding: "Here's what I noticed in your account: payday is the 25th, 7 subscriptions… Use this?" It builds trust and serves as a memory preview.
- Asking for permission just in time, rather than upfront, fits lazy users. Ask for notifications only when the first watcher is kept.
- The default-on Android notification access drew press criticism. For a finance app, default-off with an explicit ask is the safer story for judges.
- Jolly asleep, then waking up, is a cheap, charming first-run beat. An Otis tortoise "poking its head out of the shell" while the first bank sync runs fits the same pattern and fills the loading time.

### Gaps
- I found no reliable screenshot-level walkthrough of Muse's first-run screens: order, exact copy, or whether a voice setup step exists.
- I found no time-to-first-value metric for Muse or the Meta AI app.
- The Plaid connector at launch is unverified. It appears only in SEO-blog summaries.

## Memory and personalisation

### Takeaway
Across both products, Meta's model is: remember what you say in 1:1 chat, plus infer from Facebook and Instagram profile and activity (US/Canada), with control mainly by *asking it to forget*. The 2025 Meta AI app added a Memory screen (swipe to delete, Manage for bulk) and a "Memory updated" notice. Muse adds an "identity" area showing what it stored, and a full audit trail. The November 2026 "Active Memory" update separates temporary from permanent facts and checks freshness. Critics say deletion is incomplete and data use is broad. The EU gets less.

### Cited Findings
- [Official, Sep 2026] Muse "remembers what matters to a person" and can "act on details that person only mentioned once." Examples: a saved Instagram recipe reel becomes a grocery list, and it remembers friends' dietary restrictions. Users can "always tell it to 'forget' specific things it's learned." There is a "complete audit trail of everything it has done and plans to do." — [Meta newsroom](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/)
- [Reviewer-ish, Sep 12 2026] Muse has an **identity area** showing what it has stored. Other surfaces: activity log, approvals queue, an "upcoming" section for recurring tasks. — [MindStudio](https://www.mindstudio.ai/blog/meta-muse-ai-agent)
- [Official, Sep 2026] Privacy disclosures:
  - Muse runs in a dedicated VM ("Muse Secure VM").
  - A separate **Sentinel** agent must approve anything sent to the internet and "asks the person for permission when needed."
  - There is no visibility into passwords or payment methods.
  - Users can opt out of training.
  - Conversations and VM data are not shared with ad systems.
  - "Muse Confidential VM," with user-held keys, is planned.
  — [Meta newsroom](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/)
- [Official, Sep 2026] Granular access per service: people choose whether Muse "reads their mail or can also send on their behalf," and "can change access or disconnect a service whenever they want." — [Meta newsroom](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/)
- [Secondary, Nov 2026] **Active Memory** (announced 2026-11-06) separates temporary from permanent facts and checks whether information is still current. Example: a lease end date mentioned weeks earlier connects to a later question about moving costs. Meta's internal figure is 90% correct use of critical context, up from 76% (not independently verified). — [i-SCOOP, Nov 7 2026](https://www.i-scoop.eu/meta-ai-active-memory/)
- [Secondary] The article describes no memory UI. Its only concrete method is to ask "What do you remember about me?" and request deletion. — [i-SCOOP](https://www.i-scoop.eu/meta-ai-active-memory/)
- [Earlier, Official, Jan 2025] Meta AI memory works in 1:1 chats, not group chats. It uses profile info (for example, home location) and Reels viewing; memories are deletable anytime; US/Canada only. — [Meta newsroom, Jan 2025](https://about.fb.com/news/2025/01/building-toward-a-smarter-more-personalized-assistant/); [TechCrunch, Jan 27 2025](https://techcrunch.com/2025/01/27/meta-ai-can-now-use-your-facebook-and-instagram-data-to-personalize-its-responses)
- [Earlier, Official help center, via search snippet, not fully fetched] In the Meta AI app, remembered details can be removed by asking Meta AI to forget, or on the **Memory** screen: swipe to delete one item, or use **Manage** to select several. A "Memory updated" message appears when something is saved. — [Meta Help Center](https://www.meta.com/help/artificial-intelligence/1152856459900216/) (my fetch returned only a cookie wall, so this is snippet-level)
- [Earlier, Reviewer, 2025] Critics say deleting chats or memory doesn't always fully erase the data, and the app offered no way to *prevent* saving memories. — [Sherwood News](https://sherwood.news/tech/report-metas-ai-app-memory-raises-privacy-concerns/)
- [Reviewer/press, Oct 2026] Reporting (WIRED via Gizmodo, and TIME) described Muse building hourly-updated profiles of people in users' lives, including non-users. Meta said it uses only public and user-shared info. TIME reported that deleting a message did not always erase the original. — summarised in [i-SCOOP](https://www.i-scoop.eu/meta-ai-active-memory/); primary articles not fetched
- [Secondary] **EU:** Meta AI has been in EU apps since March 2025 with fewer features. EU personal memory is unconfirmed. The Muse agent app has no EU date (one blog claims a UK launch on 2026-11-24, unverified). AI chats are not used for ads in the EU, UK or South Korea; elsewhere they have been since 2025-12-16. WhatsApp "Incognito Chat with Meta AI" has no cross-conversation memory. — [i-SCOOP](https://www.i-scoop.eu/meta-ai-active-memory/)
- [Reviewer, Sep 2026] Muse asked before using an inferred family profile built from email. — [Lenny's Newsletter](https://lennysnewsletter.com/p/how-i-ai-metas-muse-review-how-warp)

### Inferences
- **Otis "What Otis remembers" (You tab):** copy the proven mechanics: a list of plain-language memories, swipe to delete, bulk "Manage," and a transient "Otis noted that" toast (Meta's "Memory updated"). Go one step further than Meta: show the *source* of each memory ("from your bank: salary on the 25th" vs "you told me") and a "Forget" control. That is the "why am I seeing this" explanation Meta lacks.
- Active Memory's temporary vs permanent split maps well to finance: "rent is €900" is permanent, "saving for a trip in March" is temporary with an expiry. A visible expiry is a differentiator.
- Meta's biggest trust damage came from breadth (inferring about non-users, cross-app data, ads) and from incomplete deletion. Otis's "friendly not big-brother" stance should say explicitly: only your connected bank data, never used for ads, delete means delete (local-first, sandbox data in the demo).
- Meta's per-service "read vs act" choice maps to Otis Sources: "read transactions" only, since Otis never moves money.

### Gaps
- I couldn't fetch the current (2026) Meta AI or Muse help pages for memory. Exact screens and toggle names for the Muse identity area are unknown.
- I found no evidence of a per-memory "why" explanation in either product.
- No authoritative EU details for Muse-era memory.

## Surfaces: chat vs non-chat; home structure

### Takeaway
Both products have moved well beyond a chat box.
- **Meta AI app (2025 → 2026):** Home with prompts/conversation starters, History, and a Discover feed of others' shared prompts. Then Vibes (an AI video feed, Sep 2025), voice with live interruption, Live AI camera (May 2026), shopping mode with a Marketplace map/grid, and glasses companion integration.
- **Muse agent app:** organised around **Feed (proactive suggestions), Ideas (starter packs), Goals (by life area, e.g. health, finance), Library/Artifacts, side chats by topic, an approvals queue, an activity log, "upcoming" recurring tasks, and identity.** It also runs inside WhatsApp, and glasses are "coming soon."

### Cited Findings
**Muse agent app**
- [Official] Muse makes "suggestions unprompted." For long tasks it "keeps working after people close the app, and comes back when something changes or when it needs approval." It checks before sensitive actions (sending email, purchases). Access points: app (mobile and desktop), WhatsApp, text messages, voice mode. — [Meta newsroom](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/); [ai.meta.com/muse](https://ai.meta.com/muse/)
- [Official] Give Muse a goal and it builds an action plan, tracks progress, and suggests ideas "ready to act on... under your direction." If a tool is missing, "Muse builds one." Money appears as headings like "saving money" and "shopping smarter," with no bill or subscription specifics. — [ai.meta.com/muse](https://ai.meta.com/muse/)
- [Reviewer-ish, Sep 12 2026] Surfaces:
  - main ongoing chat plus topic "side chats"
  - Feed (suggestions)
  - Goals (categorised, e.g. health, finance, career)
  - Artifacts (media)
  - activity log, approvals queue, "upcoming" recurring tasks, identity area
  A hands-on test found Muse **missed some accounts in a subscription audit**. — [MindStudio](https://www.mindstudio.ai/blog/meta-muse-ai-agent)
- [Reviewer, Sep 21 2026] The product is organised around feed, ideas, goals and library.
  - **Morning brief:** a PDF family newsletter with a "Talk at the Table" section; flagged scheduling conflicts.
  - **Goal:** gathered context over a few turns, set a reminder, tracked progress ("zero percent annoyed").
  - Per-task activity feed of steps.
  - **Status avatar:** instead of a spinner, the avatar shows a little laptop while working and an orb while creating media.
  - Weak spot: browser use (wrong shoe colourway, wrong movie).
  — [Lenny's Newsletter](https://lennysnewsletter.com/p/how-i-ai-metas-muse-review-how-warp)
- [Secondary] The approval prompt reportedly offers allow once, always allow, or deny, per Meta's help page as summarised in search results. The fetched sources didn't confirm it. — search summary referencing a Meta help page; [Fullstack](https://www.fullstack.com/blog/inside-metas-muse-permissions-tools-and-personal-ai) (Nov 9 2026) confirms approval prompts but not the three options.

**Meta AI app**
- [Earlier, Official, Apr 2025] Home screen and Discover feed (share and remix prompts). "Nothing is shared to your feed unless you choose to post it." Full-duplex voice demo toggle, and a "Ready to talk" setting for voice-on-by-default. Merged with the Meta View glasses app: glasses conversations continue in the app's History tab. — [Meta newsroom, Apr 29 2025](https://about.fb.com/news/2025/04/introducing-meta-ai-app-new-way-access-ai-assistant/)
- [Earlier, Reviewer, 2025] Launch screenshots showed Home (Meta AI prompts), History, and Discover (popular public queries). — search summary of coverage
- [Earlier, Reviewer, Jun 2025] **Discover feed privacy backlash:** users unknowingly made chats public. Meta added a "avoid sharing personal or sensitive information" warning on "post to feed." — [Engadget](https://www.engadget.com/social-media/meta-warns-users-to-avoid-sharing-personal-or-sensitive-information-in-its-ai-app-233900625.html); [TechRadar](https://www.techradar.com/computing/artificial-intelligence/i-dont-like-the-idea-of-my-conversations-with-meta-ai-being-public-heres-how-you-can-opt-out)
- [Earlier, Official, Sep 2025] **Vibes:** a short-form feed of AI-generated videos to create and remix, in the Meta AI app and meta.ai. TechCrunch called it "AI slop." It later expanded to Europe, and a standalone app was tested. — [Meta newsroom](https://about.fb.com/news/2025/09/introducing-vibes-ai-videos/); [TechCrunch, Sep 25 2025](https://techcrunch.com/2025/09/25/meta-launches-vibes-a-short-form-video-feed-of-ai-slop); [Engadget](https://www.engadget.com/ai/meta-is-giving-its-ai-slop-feed-an-app-of-its-own-192208200.html)
- [Official, Apr–May 2026] With Muse Spark:
  - Instant vs Thinking modes; parallel subagents for complex tasks.
  - Voice where you can "interrupt, switch topics, or swap languages," while it generates images and pulls recommendations from Reels and maps.
  - **Live AI** camera mode is coming to the app (it was glasses-only before).
  - **Shopping mode:** Marketplace and web results with a map view, refined by price, style or distance; @brand or creator content in a product grid.
  - In WhatsApp, Instagram, Facebook, Messenger and Threads: search bars, group chats, posts. "Side chats" in group chats give a "quick, private answer." @meta.ai mentions in Threads.
  — [Meta newsroom](https://about.fb.com/news/2026/04/introducing-muse-spark-meta-superintelligence-labs-first-model-built-to-prioritize-people/); [9to5Mac, May 12 2026](https://9to5mac.com/2026/05/12/meta-ai-app-enhanced-with-new-features-using-muse-spark-heres-whats-new/)
- [Reviewer, May 2026] The Meta AI app was #4 free app on the US App Store. — [9to5Mac](https://9to5mac.com/2026/05/12/meta-ai-app-enhanced-with-new-features-using-muse-spark-heres-whats-new/)

### Inferences (mapping to Otis)
- **Home:** Muse's Feed of proactive suggestions = Otis Home (glance plus story cards plus at most 3 proposals). Meta has no cap on suggestions. Otis's hard cap of 3 is a defensible "calm" differentiator.
- **Watching tab:** Muse's Goals plus "upcoming" recurring tasks plus per-task activity log map closely to Otis Watching (each watcher shows what it checks, when it last ran, and what it found). The activity-log transparency was singled out by a reviewer as a highlight.
- **Proposals:** Muse's approval queue (allow once / always / deny, if confirmed) is structurally the same as Otis's Keep it / Not now / Never. That gives judges an industry precedent.
- **Side chats by topic:** a possible future pattern, e.g. a chat thread attached to each watcher. Not needed for MVP.
- **Morning brief / newsletter:** an artifact with personality ("Talk at the Table") is the analogue of an Otis story card such as a "payday recap."
- **Avoid:** public or social feeds (the Discover backlash) and generative "slop" feeds (Vibes). Neither suits finance.
- **WhatsApp channel:** Muse lives in the user's messaging app. For Otis, iOS push notifications are the equivalent "comes back when something changes" channel.

### Gaps
- No verified screenshot of the Muse home or feed layout: tab bar order, card design.
- No reliable info on Muse widgets or Lock Screen surfaces, or on Meta AI app iOS widgets in 2026.
- I couldn't fetch the TechRadar or Tom's Guide Muse Spark hands-ons (TechRadar returned only page chrome).

## Visual and tone choices: persona, mascot, copy

### Takeaway
Muse has a mascot, **Jolly**: a fuzzy, customisable creature with rosy cheeks that sleeps and wakes on launch. It started as a placeholder, was kept at Zuckerberg's insistence, and now carries the marketing. Status is shown through the avatar (laptop while working, orb while creating), not spinners. The copy aims to be warm and specific and to avoid jargon (no "crons/tools/plugins"), though a reader spotted "artifacts" and "connectors" in the UI. Critics call such mascots marketing that borrows from children's iconography. OpenAI's comparable "Dots" (Sep 29 2026) are optional.

### Cited Findings
- [Reviewer, Fortune, Oct 2 2026]
  - Jolly is "a fuzzy, customizable mascot with rosy cheeks."
  - Users can name their agent, and animated cues show when an agent is working.
  - Prof. Justin Joseph: a cute character signals "approachable, safe, trustworthy, easy to use."
  - Alexandr Wang posts Jolly memes; Spotify and GitHub made Jolly versions to announce integrations.
  - Critics: Ed Zitron ("entirely marketing"); Fairplay's Josh Golin ("children's iconography," asked regulators to look at whether children are targeted).
  - OpenAI's Dots (Sep 29) are optional characters with accessories, not required to get started.
  - Meta declined to comment on Jolly's design.
  — [Fortune](https://fortune.com/2026/10/02/meta-openai-ai-agent-mascots-jolly-dots-trust/)
- [Reviewer/podcast, Nov 2026] Jolly sleeps on app open and wakes up. It began as a placeholder avatar and was created by lead designer Alex Cornell; "Jolly stays" was decided about a week before launch. An ad campaign featuring Jolly confused viewers, while word of mouth worked better. — [BigGo](https://finance.biggo.com/news/443c7c91dcb38529); [Lenny episode](https://www.lennysnewsletter.com/p/metas-muse-how-we-launched-the-most)
- [Reviewer, Sep 21 2026] Avatar shows a laptop while doing tasks and an orb while creating media. Copy avoids "crons, tools, plugins, connectors." Tone is "warm and specific without being overly agreeable." A reader comment disputes the jargon claim ("artifacts," "connectors" appear). — [Lenny's Newsletter](https://lennysnewsletter.com/p/how-i-ai-metas-muse-review-how-warp)
- [Official] Positioning language: "the world's first personal AI agent built for everyone." Talking to it is like "messaging another person." Muse Spark is "purpose-built to prioritize people." — [Meta newsroom, Sep 2026](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/); [Meta newsroom, Apr 2026](https://about.fb.com/news/2026/04/introducing-muse-spark-meta-superintelligence-labs-first-model-built-to-prioritize-people/)

### Inferences
- This validates Otis the tortoise as a concept. A mascot was Meta's chosen trust device for an agent that acts on your behalf.
- Copy these mechanics:
  - mascot state as the progress indicator (Otis "walking" while a watcher runs, in its shell while paused)
  - a wake-up moment on first open
  - letting users name or customise lightly (optional)
- Lessons from the criticism:
  - Keep Otis adult-friendly and understated, so it doesn't read as childish in a money context.
  - Don't lean on the mascot in place of showing value. Meta's own Jolly ad didn't explain the product, and seeing real use did.
  - Keep jargon out of the UI ("watcher" is fine; avoid "tool," "agent run," "connector"). Reviewers will notice slips.
- The "Pause" control in the You tab maps to the shell metaphor (Otis retreats into its shell).

### Gaps
- No official Meta copy guidelines or tone documentation. I found no detail on which parts of Jolly are customisable.
- I found no information on whether the Meta AI app (as opposed to the Muse app) has a persona or mascot in 2026. Evidence suggests it has none.
