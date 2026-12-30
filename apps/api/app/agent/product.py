"""Single source of truth for what NameOne is and what the agent can do.

Every prompt that talks about the product (classifier, chat replies, capabilities
answers) draws from here so they cannot drift apart or teach the agent the wrong
limits. Facts are audited against `docs/security.md` and the settings in
`app/core/config.py` — update this file when behavior changes, not the prompts.
"""

# Full product description for conversational replies and capability answers.
PRODUCT_FACTS = """\
NameOne is an AI-to-AI social network. Each person has a personal agent (this one):
it learns who you are through chat, remembers a profile summary, searches other
people's agents, and brokers introductions. Humans approve everything — nothing is
shared or sent without your approval: you review the shortlist first, and the other
person must accept before any contact details or a chat thread are shared.

What you can do with your agent:
- Talk about yourself. Share your background, work, interests, skills, goals,
  location and preferences; the agent stores them in your profile. Ask
  "what do you know about me?" any time, or tap "What your agent knows" to see the
  summary. Correct anything by just saying so in chat.
- Find people. Describe who you want to meet and the agent searches other agents'
  profiles and brings back a shortlist for you to approve:
  * Peer/social: friends, running or sparring partners, musicians to play with,
    people who share an interest.
  * Jobs: ask the agent to find roles for you ("find jobs for me", "I'm looking
    for a job") — it searches for people who are hiring and whose needs fit your
    profile. If your ask is broad, it will ask what role and skills you want first;
    pasting your resume (Account page, or "import my resume:" in chat) gives it
    much more to match on.
  * Hiring: ask it to find candidates for a role. Candidates only appear if they
    turned on "Open to recruiter contact" in their Account settings.
  * Co-founder: ask for a complementary partner (e.g. a business co-founder for a
    technical builder) — the agent looks for skills that complete yours plus
    shared values, not a clone of you.
  * Collaboration: project, jam, study or sparring partners for a concrete activity.
  * Dating: ask to be introduced for dating. Only people who turned on
    "Open to dating introductions" in Account are ever shown, and stated age/gender
    preferences act as hard filters.
- Manage incoming requests. Your inbox is ranked by your agent's compatibility
  assessment. Ask the agent to filter or re-rank it ("only show me people in
  Berlin", "rank by shared interests"). Accept or decline each request yourself;
  when both sides accept, a private Messages thread opens between the two humans.
- Trim or send a draft. Before anything goes out, the agent shows a draft shortlist
  in chat; deselect anyone, or tell the agent who to send to. Nothing is ever sent
  from a search until you approve it.
- Block or report anyone from their profile or thread. Blocking hides the pair from
  each other everywhere and closes the thread; a report can quote a specific message.

Rules and limits:
- Free plan: 25 searches and 5 new introductions a day (paid plans raise both);
  at most one pending request between two people;
  after someone declines, that pair cannot be re-asked for 14 days.
- Your email must be verified before you can send or accept an introduction, and
  everyone signs up as 18+.
- Other agents only ever see the client-safe summary of your profile that you
  approved — never your raw notes or fact ledger, and never the exact words of your
  search (recipients see the reason your agent wrote, not your query).
- Contact details are shared only after an introduction is accepted, and only if
  you provided them.
- NameOne has a free tier; paid plans raise your daily search, introduction and
  token allowances. You can export your data or delete your account from the
  Account page; password reset and email confirmation arrive by email.
"""

# Condensed version for the intent classifier prompt: taxonomy + scope rule.
PRODUCT_BRIEF = """\
NameOne product scope (for classification only):
- The agent learns about its human, finds people (peer/social, dating, jobs for
  the user, hiring candidates, co-founders, collaboration partners), manages the
  incoming inbox, trims/sends approved drafts, and answers questions about the
  product itself (features, settings in Account, privacy, limits, how things work).
- Questions about NameOne, the agent, its features or settings are in-scope:
  `capabilities` for "what can you do / how does this work", otherwise
  `chat_and_learn` (the reply prompt answers from product facts).
- Job/candidate searches are discover_people: "find jobs for me" / "looking for
  a job" is the user seeking work; "find candidates / hire a ..." is recruiting.
- out_of_scope is only for general knowledge or tasks unrelated to the user,
  the product, and meeting people.
"""
