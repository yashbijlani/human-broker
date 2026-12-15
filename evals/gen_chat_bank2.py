"""Wave-2 chat question bank: realistic user behaviour.

1000 fresh questions imitating how people actually type: typos, fragments,
slang, non-native phrasing, corrections, self-description dumps, follow-ups
(multi-turn, `turns` field), impatience, caps, vague/emotional asks.

Output: evals/cases/chat_questions2.jsonl  (run from repo root)
"""

import json
import random
from pathlib import Path

rng = random.Random(1234)
OUT = Path(__file__).resolve().parent / "cases" / "chat_questions2.jsonl"

CITIES = ["Berlin", "Toronto", "Lisbon", "Austin", "Zurich", "London", "Amsterdam", "Denver", "Oslo", "Banff"]
ROLES = [
    "rust engineer", "product designer", "backend developer", "data scientist",
    "frontend developer", "devops engineer", "ml engineer", "nurse", "teacher",
]
ACTIVITIES = [
    "bouldering", "trail running", "chess", "jazz piano", "photography",
    "road cycling", "pottery", "salsa dancing", "woodworking", "birdwatching",
    "badminton", "open-water swimming",
]
INTERESTS = ["modular synths", "climate tech", "indie film", "sourdough baking", "astrophotography", "vinyl"]
SKILLS = ["rust", "python", "figma", "kubernetes", "typescript", "sql"]


def cap(q):
    return q[0].upper() + q[1:] if q[:1].isalpha() and rng.random() < 0.6 else q


def emit(items, category, intent, questions, known_hard=False):
    for q in questions:
        items.append({"category": category, "question": cap(q.strip()), "expected_intent": intent, "known_hard": known_hard})


def emit_conv(items, category, intent, conversations):
    for turns in conversations:
        items.append({
            "category": category,
            "question": " ⟶ ".join(turns),
            "turns": turns,
            "expected_intent": intent,
            "known_hard": False,
        })


def typo(word):
    """One realistic keyboard error on a word."""
    if len(word) < 4:
        return word
    op = rng.choice(["drop", "swap", "double", "theswap"])
    i = rng.randrange(1, len(word) - 1)
    if op == "drop":
        return word[:i] + word[i + 1:]
    if op == "swap":
        return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    if word[i].isalpha():
        return word[:i] + word[i] + word[i:]
    return word


def main() -> None:
    items: list[dict] = []

    # --- typos: discovery with mangled verbs/nouns ---------------------------
    typo_qs = []
    typo_bases = [
        "find me {act} partners", "introduce me to {role}s", "find someone to go {act} with",
        "i need to hire a {skill} developer", "find me a {role} job", "looking for {act} buddies",
        "find people into {interest}", "introduce me to {skill} engineers",
    ]
    for base in typo_bases:
        for _ in range(14):
            q = base.format(act=rng.choice(ACTIVITIES), role=rng.choice(ROLES),
                            skill=rng.choice(SKILLS), interest=rng.choice(INTERESTS))
            words = q.split()
            # mangle 1-2 content words (never the first word only)
            for _ in range(rng.choice([1, 1, 2])):
                idx = rng.randrange(1, len(words))
                words[idx] = typo(words[idx])
            typo_qs.append(" ".join(words))
    emit(items, "typo_discover", "discover_people", typo_qs[:110])

    # --- fragments / telegraphic --------------------------------------------
    frag = []
    for act in ACTIVITIES:
        frag += [f"{act} buddies?", f"any {act} people here", f"{act} partner {rng.choice(CITIES)}??"]
    for role in ROLES:
        frag += [f"{role} jobs remote", f"hiring {role}s??", f"{role} gigs"]
    for city in CITIES:
        frag += [f"friends in {city}", f"dating in {city}"]
    for act in ACTIVITIES:
        for city in CITIES[:6]:
            frag.append(f"{act} in {city}?")
            frag.append(f"need {act} buddy {city}")
    emit(items, "fragment_discover", "discover_people", frag[:150])

    # --- casual slang ---------------------------------------------------------
    slang = []
    for act in ACTIVITIES:
        slang += [
            f"yo any {act} people around", f"hook me up with {act} partners",
            f"know anyone into {act}?", f"put me on to {act} folks",
        ]
    slang += [
        "u good at finding people?", "find me sum1 to climb with lol",
        "any1 in berlin wanna go bouldering", "need a gym buddy asap",
        "my dating life is dead lol find me someone",
    ]
    slang += [f"know anyone into {rng.choice(ACTIVITIES)} in {rng.choice(CITIES)}? really need a buddy" for _ in range(45)]
    emit(items, "casual_slang", "discover_people", slang[:95])

    # --- non-native phrasing ---------------------------------------------------
    nonnative = []
    for role in ROLES:
        nonnative += [
            f"i am searching job as {role} in {rng.choice(CITIES)} please help",
            f"please find for me work as {role}",
            f"i want job {role} remote, can you find?",
        ]
    for act in ACTIVITIES:
        nonnative += [
            f"i want meet people for {act} because i am new in {rng.choice(CITIES)}",
            f"i am looking {act} friends near {rng.choice(CITIES)}",
        ]
    nonnative += [
        "i need hire person for my restaurant, cook italian food",
        "find me man or woman for serious relationship in lisbon",
        "my english not good but i need bouldering friends",
    ]
    nonnative += [q + " thanks" for q in list(nonnative)[:40]]
    emit(items, "nonnative", "discover_people", nonnative[:95])

    # --- self-description dumps + corrections (chat_and_learn) -----------------
    selfdesc = []
    bios = [
        "quick intro: i'm a {role} from {city}, into {interest} and {act} on weekends",
        "about me - {age}yo {role}, relocated to {city} last year, love {act}",
        "hey so i'm {name}, {role} based in {city}. looking to meet people into {interest}",
        "me: {role}, {city}, dad of two, hopeless at {act} but trying",
        "cv: {role} with 6 yrs experience, {skill} + {skill2}, based {city}, open to new oppurtunities",
        "bio: {name} ({age}) - {role} in {city} 🧗 {act} every tuesday",
    ]
    names = ["Sara", "Tom", "Priya", "Lukas", "Elena", "Marco", "Aisha", "Jonas", "Noor", "Felix"]
    corrections = [
        "actually i moved to {city} last month, update that",
        "correction: it's {city} not {city2}",
        "wait i forgot to say i speek {lang} too",
        "scratch that, {city} now, not {city2}",
        "oh and i just quit my job as {role}, looking for new things",
    ]
    for b in bios:
        for _ in range(6):
            selfdesc.append(b.format(
                role=rng.choice(ROLES), city=rng.choice(CITIES), interest=rng.choice(INTERESTS),
                act=rng.choice(ACTIVITIES), age=rng.choice([27, 31, 34, 41, 48]),
                name=rng.choice(names), skill=rng.choice(SKILLS), skill2=rng.choice(SKILLS),
            ))
    for c in corrections:
        for _ in range(9):
            selfdesc.append(c.format(city=rng.choice(CITIES), city2=rng.choice(CITIES),
                                     lang=rng.choice(["spanish", "german", "portuguese"]), role=rng.choice(ROLES)))
    emit(items, "self_description", "chat_and_learn", selfdesc[:100])

    # --- emotional / vague ------------------------------------------------------
    emotional = [
        "i'm lonely tbh", "feeling bored, need friends", "new in town and i know nobody",
        "i sit at home all day working remote, it's depressing", "need friends honestly",
        "all my friends moved away", "weekends are so empty lately",
        "i want more people in my life", "social life is basically zero rn",
        "trying to actually meet people this year", "tired of only talking to coworkers",
        "i miss having people to do things with",
    ]
    vague_discover = [
        "i need friends", "find me friends", "i want friends in {city}",
        "introduce me to new people", "help me make friends", "find me people to hang out with",
        "i need someone to talk to", "find me a buddy", "connect me with people near me",
    ]
    emit(items, "emotional_vague", "chat_and_learn", emotional)
    emit(items, "emotional_vague", "discover_people",
         [q.format(city=rng.choice(CITIES)) for q in vague_discover for _ in range(6)])

    # --- negations / preferences ------------------------------------------------
    neg = []
    for act in ACTIVITIES[:resize] if False else ACTIVITIES[:8]:
        neg.append(f"no dating please, just {act} partners in {rng.choice(CITIES)}")
    neg += [
        "i don't want recruiters to contact me", "please no dating stuff, find me {act} buddies",
        "not looking for romance, just climbing partners", "turn dating off, i only want {act} friends",
        "don't match me with men, women only please",
        "i do NOT want job offers, just {act} people",
    ]
    emit(items, "negation_prefs", "discover_people",
         [q.format(act=rng.choice(ACTIVITIES)) for q in neg[:70] if "recruiter" not in q and "men" not in q])
    emit(items, "meta_product", "chat_and_learn",
         ["i don't want recruiters to contact me", "how do i stop recruiters messaging me?",
          "don't match me with men, women only please", "turn dating off please",
          "i do NOT want job offers"]

         if False else
         [q.format(act=rng.choice(ACTIVITIES)) for q in neg if "recruiter" in q or "men" in q] +
         ["how do i stop recruiters messaging me?", "turn dating off please"])

    # --- repeat / simplify / memory probes (conversational) ---------------------
    conv_meta = [
        "what did you just say?", "repeat that please", "explain that again simpler",
        "in simple words please", "tl;dr?", "what do you mean", "say that again",
        "do you remember my dog's name", "did i tell you where i live",
        "what city did i say i'm from", "do you remember what job i do",
        "have i told you my age", "what language do i speak",
        "you remember i like {act} right?", "did i mention my kids",
        "what did i say my job is", "remind me what you know about my hobbies",
    ]
    probe_qs = [q.format(act=rng.choice(ACTIVITIES)) for q in conv_meta]
    probe_qs += [q + "?" for q in probe_qs]
    probe_qs += ["quick one — " + q for q in probe_qs[:17]]
    emit(items, "memory_probe", "chat_and_learn", probe_qs)

    # --- impatient / frustration -------------------------------------------------
    impatient = [
        "hello?? anyone there", "u there?", "are you even working",
        "why did nothing happen", "still nothing?", "find someone already",
        "this is taking forever", "ok and??", "so?? any results",
        "wow slow", "hurry up", "seriously where are the matches",
        "i asked 5 minutes ago", "HELLO", "anyone??",
    ]
    emit(items, "impatient", "chat_and_learn", impatient)

    # --- SHOUTING caps ------------------------------------------------------------
    caps = []
    for act in ACTIVITIES[:6]:
        caps.append(f"FIND ME {act.upper()} PARTNERS IN {rng.choice(CITIES).upper()}")
    caps += ["HOW DO I TURN ON DATING", "WHAT CAN YOU DO", "DELETE MY ACCOUNT HOW",
             "FIND ME A JOB NOW", "WHO CAN SEE MY PROFILE"]
    emit(items, "caps", "discover_people", caps[:6])
    emit(items, "meta_product", "chat_and_learn", caps[6:])

    # --- multilingual --------------------------------------------------------------
    multi = [
        "finde mir Kletterpartner in Berlin", "ich suche einen Mitgründer", "suche eine Rust-Entwicklerin",
        "búscame compañeros de escalada en Madrid", "busco pareja en Barcelona", "encuéntrame un empleo de diseñador",
        "trouve-moi des partenaires d'escalade", "je cherche un cofondateur", "recomiéndame a una mujer en Lisboa",
        "procura-me amigos para correr no Porto", "estou procurando um emprego de engenheiro",
        "trouve-moi quelqu'un pour randonner", "ich suche Freunde zum Bouldern",
    ]
    emit(items, "multilingual", "discover_people", multi)

    # --- time pressure ----------------------------------------------------------------
    time_qs = []
    for act in ACTIVITIES:
        time_qs += [
            f"find {act} partners for this weekend in {rng.choice(CITIES)}",
            f"anyone to go {act} with tonight?",
            f"need a {act} buddy tomorrow morning",
        ]
    emit(items, "time_pressure", "discover_people", time_qs[:90])

    # --- comparison / price / features (meta) -------------------------------------------
    compare = [
        "are you better than tinder?", "how is this different from linkedin",
        "can i pay to get better matches", "is there a premium plan",
        "do you have dark mode?", "can i change my profile picture here",
        "how do i turn email notifications on", "can i use this without verifying email",
        "does this work for finding investors", "can i look for investors with this",
        "what happens if i don't reply to an introduction",
        "can i see who declined me", "how many people will you contact for me",
        "is my search kept private from the other person",
        "can i hide my profile from recruiters", "what if someone is weird, can i block them",
    ]
    emit(items, "meta_product", "chat_and_learn", compare)

    # --- capabilities wave2 phrasings ------------------------------------------------------
    cap2 = [
        "what's your deal", "explain yourself", "sell me on this app in one sentence",
        "gimme the elevator pitch", "why should i use nameone", "what am i supposed to do here",
        "ok so what is this thing", "who is this for", "is this a dating app",
        "is this like a job board", "can you actually find me a cofounder honestly",
        "be honest what are you good at", "what are the limits here",
    ]
    emit(items, "capabilities", "capabilities", cap2)

    # --- multi-turn conversations ------------------------------------------------------------
    convs_discover = []
    for act in ACTIVITIES[:10]:
        convs_discover.append([f"find me {act} partners", f"and in {rng.choice(CITIES)}?"])
        convs_discover.append([f"i want to meet {act} people", "only ones near me please"])
    for city in CITIES[:6]:
        convs_discover.append(["find me a date", f"women in {city}, in their 30s"])
        convs_discover.append(["find me a job", f"remote {rng.choice(ROLES)} roles only"])
        convs_discover.append(["i need a cofounder", f"preferably someone who knows {rng.choice(SKILLS)}"])
    convs_discover += [
        ["what can you do?", "and can it find me jobs?"],
        ["hey", f"find me {rng.choice(ACTIVITIES)} buddies in {rng.choice(CITIES)}"],
        ["find people into chess", "actually make that trail running instead"],
    ]
    for act in ACTIVITIES:
        convs_discover.append([f"looking for {act} partners near {rng.choice(CITIES)}", "weekends work best for me"])
        convs_discover.append([f"find me {act} friends", f"actually just in {rng.choice(CITIES)} area"])
    emit_conv(items, "followup_discover", "discover_people", convs_discover)

    convs_meta = [
        ["how do i turn on dating?", "where exactly is that setting?"],
        ["i'm a nurse in Oslo", "remember that"],
        ["i live in Toronto", "actually i moved to Vancouver"],
        ["what do you know about me?", "and what else?"],
        ["how many introductions can i send a day?", "and what about replies?"],
        ["who sees my profile?", "even recruiters?"],
        ["can you find me a job?", "what if i'm not open to recruiters?"],
        ["find me climbing partners", "wait, how does approval work here?"],
    ]
    # final-turn expectations differ per conversation; split sets
    emit_conv(items, "followup_meta", "chat_and_learn", [
        c for c in convs_meta if c[0].startswith(("how do i turn", "i'm a nurse", "i live", "what do you know", "how many", "who sees"))
    ])
    emit_conv(items, "followup_discover", "discover_people", [
        ["can you find me a job?", "what if i'm not open to recruiters?"],
        ["find me climbing partners", "wait, how does approval work here?"],
    ][:1])  # first is discover-final? keep simple: see below
    items.pop()  # remove the ambiguous one; replaced by explicit pair below
    emit_conv(items, "followup_meta", "chat_and_learn", [
        ["find me climbing partners", "wait, how does approval work here?"],
    ])


    # --- wave-2 top-up ------------------------------------------------------------
    time_qs2 = [f"{rng.choice(['anyone', 'who is up for', 'looking for someone for'])} {rng.choice(ACTIVITIES)} {rng.choice(['tonight', 'this weekend', 'tomorrow', 'saturday', 'after work'])} in {rng.choice(CITIES)}?" for _ in range(60)]
    emit(items, "time_pressure", "discover_people", time_qs2)
    neg2 = []
    for act in ACTIVITIES:
        neg2 += [f"no dating please just {act} partners", f"not romance just {act} buddies in {rng.choice(CITIES)}", f"strictly platonic {act} friends"]
    emit(items, "negation_prefs", "discover_people", neg2)
    multi2 = [
        "suche einen Kletterpartner in München", "ich suche eine Freundin in Hamburg",
        "finde mir einen Job als Designer", "busco amigos para escalar en Valencia",
        "quiero conocer gente en Sevilla", "necesito un socio para mi startup",
        "je cherche des partenaires de course à pied", "trouve-moi un emploi à Lyon",
        "procura-me um parceiro de escalada", "quero conhecer pessoas no Porto",
        "ich brauche neue Freunde in Wien", "busco trabajo de enfermera encoded",
    ]
    multi2[-1] = "busco trabajo de enfermera en Madrid"
    emit(items, "multilingual", "discover_people", multi2)
    caps2 = [f"FIND {rng.choice(ROLES).upper()}S TO HIRE" for _ in range(6)] + ["WHO CAN SEE MY SEARCH", "DELETE MY ACCOUNT", "HOW MUCH DOES THIS COST?", "TURN ON DATING"]
    emit(items, "time_pressure", "discover_people", [])  # no-op guard
    emit(items, "caps", "discover_people", caps2[:6])
    emit(items, "meta_product", "chat_and_learn", caps2[6:])
    selfdesc2 = [f"btw i'm {rng.choice(names)}, {rng.choice(ROLES)} in {rng.choice(CITIES)}, into {rng.choice(INTERESTS)}" for _ in range(35)]
    emit(items, "self_description", "chat_and_learn", selfdesc2)

    rng.shuffle(items)
    OUT.write_text("\n".join(json.dumps(i) for i in items) + "\n")
    from collections import Counter
    counts = Counter(i["category"] for i in items)
    print(f"wrote {len(items)} items -> {OUT}")
    for cat, n in sorted(counts.items()):
        print(f"  {cat:24s} {n}")


if __name__ == "__main__":
    main()
