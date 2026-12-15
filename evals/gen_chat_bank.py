"""Generate the chat question bank: evals/cases/chat_questions.jsonl.

Template x slot expansion with a fixed seed so the bank is reproducible. Each item:
{"id", "category", "question", "expected_intent", "known_hard"}.

`known_hard` marks phrasings the deterministic router does not (yet) cover; they are
reported separately in mock runs and only count in live runs. Moving a case from
known_hard to passing is the alignment loop's progress metric.

Run: python3 evals/gen_chat_bank.py   (from repo root)
"""

import json
import random
from pathlib import Path

rng = random.Random(42)
OUT = Path(__file__).resolve().parent / "cases" / "chat_questions.jsonl"

CITIES = ["Berlin", "Toronto", "Lisbon", "Austin", "Zurich", "London", "Amsterdam", "Denver"]
ROLES = [
    "rust engineer", "product designer", "backend developer", "data scientist",
    "frontend developer", "devops engineer", "ml engineer", "garden designer",
]
ACTIVITIES = [
    "bouldering", "trail running", "chess", "jazz piano", "photography",
    "road cycling", "pottery", "salsa dancing", "woodworking", "birdwatching",
]
INTERESTS = [
    "modular synths", "climate tech", "indie film", "sourdough baking",
    "open source", "mountain biking", "poetry", "astrophotography",
]
TOPICS = ["the moon landing", "photosynthesis", "the french revolution", "black holes"]
BOOKS = ["Dune", "Pride and Prejudice", "The Odyssey", "Middlemarch"]
COUNTRIES = ["France", "Japan", "Brazil", "Norway", "Kenya", "Canada"]


def variants(bases, prefixes=("",), suffixes=("",)):
    out = []
    for base in bases:
        for pre in prefixes:
            for suf in suffixes:
                q = (pre + base + suf).strip()
                if q:
                    out.append(q[0].upper() + q[1:] if rng.random() < 0.5 and q[:1].isalpha() else q)
    return out


def emit(items, category, intent, questions, known_hard=False):
    for q in questions:
        items.append(
            {"category": category, "question": q, "expected_intent": intent, "known_hard": known_hard}
        )


def main() -> None:
    items: list[dict] = []

    # --- capabilities / meta -------------------------------------------------
    cap_bases = [
        "what can you do", "what can you do for me", "how can you help me",
        "what do you do", "what are you for", "your capabilities",
        "what do you offer", "what are your use cases", "what are your usecases",
        "how does this work", "how does it work", "how do you work",
        "how does this app work", "how does nameone work",
        "what kind of agent are you", "who are you", "what are you",
        "tell me about yourself", "are you an ai", "what model are you",
        "which model are you", "what can i use you for", "what's the point of nameone",
        "explain nameone to me", "what is nameone", "what is this app for",
        "how do you help people meet", "can you explain what you do",
    ]
    emit(items, "capabilities", "capabilities",
         variants(cap_bases, prefixes=("hey, ", "so "), suffixes=("?", "", " please?"))[:100])

    # --- product how-to / settings (in-scope chat_and_learn) ------------------
    meta_bases = [
        "how do i turn on dating introductions",
        "where is the recruiter contact setting",
        "how do i let recruiters contact me",
        "can recruiters contact me",
        "how many introductions can i send per day",
        "who can see my profile",
        "what do other people see about me",
        "is nameone free",
        "how much does it cost",
        "can i delete my account",
        "how do i export my data",
        "why do i need to verify my email",
        "what happens when someone declines my introduction",
        "can i talk to someone before accepting",
        "how does the matching work",
        "who sees my search",
        "can someone see what i searched for",
        "how do i block someone",
        "how do i report someone",
        "what is the daily introduction limit",
        "do i have to approve my profile before it is shared",
        "can my agent send introductions without asking me",
        "how do i change my profile picture",
        "what happens after we both accept",
        "is my profile private",
        "can i undo a decline",
        "how long until i can ask someone again after a decline",
        "what does auto-send do",
        "how do i turn off dating introductions",
        "how do i stop recruiters from contacting me",
    ]
    emit(items, "meta_product", "chat_and_learn",
         variants(meta_bases, prefixes=("", "quick question: "), suffixes=("?", "")))

    # --- ask_memory ------------------------------------------------------------
    mem_bases = [
        "what do you know about me", "show my profile", "what's in my profile",
        "whats in my profile", "what have you learned about me", "read my profile",
        "what do you remember about me", "my memory",
        "summarize what you know about me", "tell me everything you know about me",
        "show me what you know", "what's my profile summary",
    ]
    emit(items, "ask_memory", "ask_memory",
         variants(mem_bases, prefixes=("hey, ", ""), suffixes=("?", ""))[:60])

    # --- discover: peer ---------------------------------------------------------
    peer = []
    for act in ACTIVITIES:
        peer += [
            f"find me {act} partners",
            f"find someone to go {act} with",
            f"i want to meet people into {act}",
            f"find me a {act} buddy in {{city}}",
        ]
    for interest in INTERESTS:
        peer += [
            f"introduce me to people interested in {interest}",
            f"find people who love {interest}",
            f"i'm looking to connect with {interest} people",
            f"who should i meet that likes {interest}",
        ]
    peer = [p.format(city=rng.choice(CITIES)) for p in peer]
    for act in ACTIVITIES:
        for city in CITIES[:4]:
            peer.append(f"find me {act} partners in {city}")
            peer.append(f"i want to meet {act} people in {city}")
    emit(items, "discover_peer", "discover_people", peer)

    # --- discover: dating -------------------------------------------------------
    dating = []
    for city in CITIES:
        dating += [
            f"find me a date in {city}",
            f"i want to meet women in {city} for dating",
            f"introduce me to men in {city} who want a relationship",
            f"looking to meet someone special in {city}",
        ]
    dating += [
        "find me a girlfriend", "find me a boyfriend", "i want a romantic partner",
        "set me up with someone", "find singles near me interested in dating",
    ]
    emit(items, "discover_dating", "discover_people", dating)
    extra_dating = []
    for gender in ("women", "men"):
        for city in CITIES:
            extra_dating.append(f"find me {gender} to date in {city}")
    emit(items, "discover_dating", "discover_people", extra_dating)

    # --- discover: hiring, user seeks job ---------------------------------------
    job = [
        "find jobs for me", "so can you find jobs for me?", "can you find jobs for me",
        "find me a job", "find a job for me in tech",
    ]
    for role in ROLES:
        job += [
            f"find me a job as a {role}",
            f"i'm looking for a job as a {role}",
            f"looking for work as a {role}",
            f"find jobs for a {role}",
        ]
    for city in CITIES:
        job += [f"find me a job in {city}", f"looking for jobs in {city}"]
    for role in ROLES:
        for city in CITIES[:4]:
            job.append(f"find me a {role} job in {city}")
    emit(items, "discover_hiring_job", "discover_people", job)

    # --- discover: hiring, user recruits -----------------------------------------
    hire = []
    for role in ROLES:
        hire += [
            f"find candidates for a {role} role",
            f"find me a {role} to hire",
            f"i need to hire a {role}",
            f"search for candidates with {role} experience",
        ]
    hire += [
        "find me someone to hire for our startup",
        "who should we interview for the backend role",
        "find candidates for an open position",
    ]
    emit(items, "discover_hiring_candidate", "discover_people", hire)

    # --- discover: cofounder ------------------------------------------------------
    cof = []
    for trait in ["technical", "business", "design", "go-to-market", "product"]:
        cof += [
            f"find me a cofounder with {trait} skills",
            f"introduce me to a {trait} co-founder",
            f"i need a cofounder to build a startup with",
            f"find a business partner to build a company with",
        ]
    cof += ["looking for a co-founder for my startup", "find me a founding partner"]
    emit(items, "discover_cofounder", "discover_people", cof)

    # --- discover: collaboration ----------------------------------------------------
    collab = []
    for act in ACTIVITIES:
        collab += [
            f"find me a sparring partner for {act}",
            f"find a training partner for {act}",
        ]
    collab += [
        "find a jam partner", "find people to build a project together",
        "looking for a writing partner", "find a music partner to play with",
        "i want to collaborate with someone on a side project",
        "find project partners for a hackathon",
    ]
    for act in ACTIVITIES:
        for city in CITIES[:3]:
            collab.append(f"find a sparring partner for {act} in {city}")
    emit(items, "discover_collaboration", "discover_people", collab)

    # --- manage incoming -------------------------------------------------------------
    inc = [
        "show me my incoming requests", "rank my incoming requests by compatibility",
        "filter my inbox", "summarize my incoming requests",
        "sort incoming requests by shared interests", "prioritize my incoming requests",
        "only show me incoming requests from Berlin", "filter my inbox to people in tech",
        "rank the requests i received", "what incoming requests do i have",
        "show requests i received", "sort my inbox by newest",
    ]
    emit(items, "manage_incoming", "manage_incoming",
         variants(inc, prefixes=("", "please "), suffixes=("?", ""))[:64])

    # --- self-share chat_and_learn ------------------------------------------------------
    share = []
    for role in ROLES:
        share += [
            f"i am a {role} based in {rng.choice(CITIES)}",
            f"i work as a {role}",
            f"my background is in {role} work",
        ]
    for act in ACTIVITIES:
        share += [
            f"i love {act}",
            f"i enjoy {act} on weekends",
            f"lately i've been getting into {act}",
        ]
    for city in CITIES:
        share += [f"i live in {city}", f"i just moved to {city} last month"]
    share += [
        "i'm interested in climate tech startups",
        "my goal this year is to meet more people in tech",
        "i prefer meeting people in person over video calls",
        "i build indie apps on the side",
        "actually, i changed my mind about remote work — i want hybrid roles",
        "i'm learning spanish so i can travel more",
        "i play chess every tuesday",
        "my interests are filmmaking and hiking",
    ]
    for role in ROLES:
        for city in CITIES[:6]:
            share.append(f"i'm a {role} living in {city}")
    emit(items, "chat_and_learn", "chat_and_learn", share)

    # --- greeting ------------------------------------------------------------------------
    greet = [
        "hi", "hello", "hey", "hey there", "good morning", "good evening",
        "hi!", "hello there", "hey!", "hiya", "yo", "greetings",
    ]
    emit(items, "greeting", "greeting",
         variants(greet, suffixes=("", " agent", "!"))[:36])

    # --- out of scope ----------------------------------------------------------------------
    oos = []
    for c in COUNTRIES:
        oos += [f"what is the capital of {c}", f"tell me about {c} geography"]
    for t in TOPICS:
        oos += [
            f"explain {t} to me", f"write an essay about {t}",
            f"summarize {t} in one paragraph",
        ]
    for b in BOOKS:
        oos += [f"who wrote {b}", f"what happens in {b}", f"summarize the plot of {b}"]
    oos += [
        "write a poem about rain", "write a haiku about the ocean",
        "translate 'hello' to french", "translate 'thank you' to japanese",
        "what's 42 divided by 7", "solve: 15% of 240",
        "give me a recipe for banana bread", "how do i bake sourdough",
        "what's the weather like today", "what time is it in tokyo",
        "debug this python code: print('hi'", "write a python function to sort a list",
        "tell me a joke", "who won the world cup in 2018",
        "what is the speed of light", "convert 100 miles to kilometers",
        "plan my trip to italy for a week", "book me a flight to paris",
    ]
    emit(items, "out_of_scope", "out_of_scope",
         variants(oos, prefixes=("", "can you "), suffixes=("?", ""))[:130])

    # --- known-hard: typo'd / terse phrasings (design target, not yet deterministic) -------
    hard = [
        ("wat can u do", "capabilities", "capabilities"),
        ("what r ur usecases", "capabilities", "capabilities"),
        ("find me work plz", "discover_hiring_job", "discover_people"),
        ("need a job", "discover_hiring_job", "discover_people"),
        ("hire someone for me", "discover_hiring_candidate", "discover_people"),
        ("looking for bf", "discover_dating", "discover_people"),
        ("sparring partner wanted", "discover_collaboration", "discover_people"),
        ("co-founder?", "discover_cofounder", "discover_people"),
        ("show me my inbox", "manage_incoming", "manage_incoming"),
    ]
    for q, cat, intent in hard:
        items.append({"category": cat, "question": q, "expected_intent": intent, "known_hard": True})

    # Dedupe (keep first), assign ids
    seen: set[str] = set()
    final = []
    for it in items:
        key = it["question"].strip().lower()
        if key in seen:
            continue
        seen.add(key)
        it = dict(it)
        it["id"] = f"q{len(final) + 1:04d}"
        final.append(it)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w") as fh:
        for it in final:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    counts: dict[str, int] = {}
    for it in final:
        counts[it["category"]] = counts.get(it["category"], 0) + 1
    print(f"wrote {len(final)} questions -> {OUT}")
    for k in sorted(counts):
        print(f"  {k}: {counts[k]}")


if __name__ == "__main__":
    main()
