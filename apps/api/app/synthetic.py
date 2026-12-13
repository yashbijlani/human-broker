"""Deterministic synthetic profile generator for demo environments.

A demo instance with only four personas makes discovery look empty. This module composes a
large, varied population from curated pools — occupations, hobbies, personality traits,
personal ambitions, and looking-for prompts — so search has real candidates to rank and the
inbox feels alive. Everything is derived from a fixed seed, so repeated runs of `run_seed`
produce the same people.

These are fake accounts (`is_demo=True`, `is_synthetic=True`): they never send messages,
never reach out, and are wiped by `reset-demo`/`purge_demo_users`.
"""

import random

from app.agent.protocol import ProfileStructuredData

SEED = 20261203

FIRST_NAMES = [
    "Ada", "Bram", "Cleo", "Dario", "Esther", "Felix", "Greta", "Hugo", "Ines", "Joaquin",
    "Kira", "Lars", "Mona", "Nils", "Odile", "Pablo", "Quinn", "Rosa", "Soren", "Tessa",
    "Ugo", "Vera", "Wren", "Xiomara", "Yuki", "Zane", "Amara", "Bo", "Cato", "Delia",
    "Emrys", "Farah", "Gideon", "Hana", "Ivo", "Junia", "Kofi", "Lior", "Mireille", "Nadia",
    "Otto", "Priya", "Rune", "Selma", "Tomas", "Uma", "Viggo", "Wanda", "Yara", "Zeke",
    "Alba", "Bjorn", "Carmen", "Dov", "Elif", "Franka",
]

LAST_NAMES = [
    "Alvarez", "Beaumont", "Calder", "Draeger", "Ellery", "Fontaine", "Grimaud", "Halloran",
    "Iversen", "Jansen", "Kessler", "Laurent", "Moreau", "Novak", "Ohara", "Peralta",
    "Quintero", "Ravenscroft", "Solberg", "Tanaka", "Ueda", "Vasquez", "Whitlock", "Xu",
    "Yamamoto", "Zeller", "Ashby", "Bergstrom", "Castellan", "Delacroix", "Eriksen",
    "Falk", "Guerra", "Hollis", "Ibarra", "Joubert", "Kovac", "Lindqvist", "Marchetti",
    "Nakamura", "Oyelaran", "Petrakis", "Quist", "Reyes", "Salazar", "Thackeray", "Urbina",
    "Vogel", "Waverly", "Yilmaz", "Zamora", "Abrams", "Blythe", "Corvi", "Duarte", "Ekstrom",
]

CITIES = [
    "San Francisco", "New York", "Seattle", "Austin", "Boston", "Los Angeles", "Chicago",
    "Denver", "London", "Berlin", "Paris", "Toronto", "Vancouver", "Tokyo", "Singapore",
    "Zurich",
]

# (title, field phrase, professional interest, three skills, professional goal)
OCCUPATIONS = [
    ("backend systems engineer", "distributed systems and reliable APIs",
     "obsessed with failure modes and idempotent design",
     ["Distributed systems engineering in Rust and Go (8 years)",
      "Event-driven architectures, queues, and exactly-once pipelines",
      "Performance profiling and capacity planning for high-traffic services"],
     "Building infrastructure that fails gracefully instead of loudly"),
    ("applied ML researcher", "model evaluation and structured reasoning",
     "skeptical of benchmarks that don't survive contact with users",
     ["Applied machine learning with a focus on evaluation methodology",
      "Python and PyTorch for training and analysis pipelines",
      "Designing experiments that hold up under review"],
     "Publishing an honest evaluation suite the field will actually use"),
    ("staff product designer", "interaction design and typography",
     "believes spacing is half the product",
     ["Product and interaction design for complex workflows (9 years)",
      "Design systems and component architecture",
      "High-fidelity prototyping and usability research"],
     "Designing software that respects attention instead of farming it"),
    ("frontend architect", "React and TypeScript at scale",
     "keeps a lint rule for every past incident",
     ["Frontend architecture in React, TypeScript, and modern tooling",
      "State management and data-fetching patterns for large apps",
      "Accessibility engineering as a first-class requirement"],
     "Proving a large frontend can stay fast, typed, and boring"),
    ("data platform engineer", "pipelines and warehouse modeling",
     "trusts dbt tests more than most opinions",
     ["Data pipeline design with Airflow and modern ELT tooling",
      "Warehouse modeling and incremental materializations",
      "Data quality monitoring and contract testing"],
     "Turning a messy data swamp into something analysts trust"),
    ("site reliability engineer", "production resilience and observability",
     "has opinions about alert fatigue and none about hype",
     ["SRE practice: SLOs, error budgets, and incident command",
      "Kubernetes, Terraform, and progressive delivery",
      "Building observability people actually use at 3am"],
     "Getting on-call to be boring again"),
    ("security researcher", "application security and reverse engineering",
     "reads RFCs for fun",
     ["Application security reviews and threat modeling",
      "Binary analysis and reverse engineering",
      "Secure design consultation for engineering teams"],
     "Making memory-safety the boring default everywhere"),
    ("robotics engineer", "perception and motion planning",
     "trusts sensors, verifies with hands",
     ["Robot perception, sensor fusion, and state estimation",
      "Motion planning and controls in C++ and Python",
      "Field testing and hardware bring-up"],
     "Getting a warehouse robot to survive a messy aisle"),
    ("climate data scientist", "atmospheric modeling and extreme-weather analytics",
     "refreshes NOAA pages more than social media",
     ["Climate and weather data analysis at scale",
      "Statistical downscaling and extreme-event modeling",
      "Communicating uncertainty to non-specialists"],
     "Making climate risk legible for city planners"),
    ("biotech research scientist", "assay development and cell biology",
     "labels everything twice",
     ["Cell biology and assay development (7 years at the bench)",
      "High-throughput screening and analysis",
      "Scientific writing and grant support"],
     "Moving a promising marker from bench toward a real diagnostic"),
    ("quantitative analyst", "market microstructure and risk models",
     "has a bug-out bag of hedging strategies",
     ["Quantitative modeling of market microstructure",
      "Python data stacks and statistical backtesting",
      "Risk measurement and stress scenarios"],
     "Building risk models that fail loudly, not silently"),
    ("developer-tools product manager", "developer experience and product strategy",
     "answers support tickets on weekends, voluntarily",
     ["Product management for developer-facing products",
      "Roadmapping, discovery, and ruthless scope cuts",
      "Technical writing that developers actually read"],
     "Shipping a CLI so good people tweet about its error messages"),
    ("technical writer", "developer documentation and API guides",
     "deletes more words than most authors write",
     ["Developer documentation architecture and information design",
      "API reference and tutorial writing",
      "Docs-as-code toolchains and automation"],
     "Writing docs so good that support tickets drop measurably"),
    ("early-stage founder", "building a small SaaS product end to end",
     "does sales, support, and the invoicing, badly but personally",
     ["End-to-end product building: code, copy, and pricing",
      "Customer discovery and direct sales",
      "Running a tiny company without drowning in tools"],
     "Reaching 1,000 paying customers without hiring yet"),
    ("venture investor", "early-stage technical diligence",
     "still writes memos by hand before typing them",
     ["Early-stage investment diligence for deep tech",
      "Market mapping and competitive analysis",
      "Founder coaching and fundraising mechanics"],
     "Backing ten builders who make the next decade less boring"),
    ("ceramicist", "wheel-thrown stoneware and small-batch glazes",
     "weighs clay like a pharmacist",
     ["Wheel-thrown stoneware and hand-built forms",
      "Glaze chemistry and small-batch testing",
      "Kiln firing schedules and studio safety"],
     "Launching a glaze line inspired by the city's fog"),
    ("jazz pianist", "performance, composition, and teaching",
     "hears chord changes in everyday speech",
     ["Jazz piano performance and improvisation (15 years)",
      "Composition and arranging for small ensembles",
      "Teaching beginners without killing the joy"],
     "Recording an album of original nocturnes"),
    ("pastry chef", "laminated doughs and plated desserts",
     "ferments croissant dough on a schedule nobody else understands",
     ["Classical pastry technique and lamination (10 years)",
      "Menu development for seasonal ingredients",
      "Costing and production scheduling for a small kitchen"],
     "Opening a six-seat pastry counter with a fixed menu"),
    ("marine biologist", "kelp forest ecology and survey diving",
     "names individual sea stars",
     ["Ecological survey methods and scientific diving",
      "Species identification and population monitoring",
      "Datasets, R, and reproducible analysis"],
     "Publishing the first long-term kelp dataset for the region"),
    ("trauma nurse", "emergency and intensive care",
     "calm at 4am, sharp at handover",
     ["Emergency and intensive-care nursing (12 years)",
      "Trauma resuscitation and rapid assessment",
      "Precepting new nurses through their first year"],
     "Building a peer-support program for night-shift staff"),
    ("wilderness guide", "backpacking and alpine trips",
     "packs a spare headlamp for other people",
     ["Wilderness leadership, navigation, and risk management",
      "Group facilitation for nervous first-timers",
      "Leave-no-trace practice and route planning"],
     "Starting a scholarship fund for first-time backpackers"),
    ("literary translator", "novels and essays between French, Japanese, and English",
     "argues with dictionaries",
     ["Literary translation from French and Japanese (9 years)",
      "Close reading and stylistic editing",
      "Managing rights, deadlines, and revision rounds"],
     "Translating a 700-page modernist novel by 2028"),
    ("urban planner", "public space and transit-oriented development",
     "photographs curb cuts on vacation",
     ["Urban planning policy and zoning analysis",
      "Community engagement and participatory design",
      "GIS mapping and scenario modeling"],
     "Getting one parklet through committee this year"),
    ("documentary filmmaker", "long-form nonfiction editing",
     "has 400 hours of footage about one lighthouse",
     ["Documentary directing and editing (long form)",
      "Field sound recording and interview craft",
      "Grant writing and festival strategy"],
     "Finishing the lighthouse film and finding it an audience"),
    ("sommelier", "wine program curation and staff training",
     "can blind-taste a Chenin from the Loire at forty paces",
     ["Advanced wine service and program curation",
      "Blind tasting and region-level identification",
      "Staff training and list writing for busy rooms"],
     "Writing a field guide to underappreciated alpine wines"),
    ("comic-book letterer", "hand lettering and sound design on the page",
     "owns more brushes than fonts",
     ["Comic lettering, balloon placement, and page rhythm",
      "Sound effects design and display type",
      "Production and pre-press for print"],
     "Lettering an oversized hardcover fantasy series"),
    ("wind-turbine technician", "turbine maintenance and climbing",
     "considers 80 meters a normal commute",
     ["Turbine inspection, maintenance, and repair",
      "Rope access and high-voltage safety",
      "SCADA diagnostics and fault analysis"],
     "Training the next cohort of techs, properly"),
    ("data journalist", "investigations with spreadsheets and maps",
     "files public-records requests like postcards",
     ["Data analysis and visualization for journalism",
      "Public records research and court data",
      "Statistical literacy and skeptical sourcing"],
     "Publishing an investigation that changes a local ordinance"),
    ("mycologist", "fungi cultivation and forest ecology",
     "talks about mycorrhizal networks at dinner uninvited",
     ["Fungi cultivation and sterile technique",
      "Forest ecology and species surveys",
      "Teaching workshops for new growers"],
     "Mapping the fungal diversity of one watershed for a decade"),
    ("stand-up comedian", "long-form storytelling sets",
     "rewrites the same minute for a month",
     ["Writing and performing long-form comedy sets",
      "Hosting and crowd work",
      "Editing taped sets down to the good minute"],
     "Recording a special in a 60-seat room"),
    ("bookbinder", "fine bindings and paper conservation",
     "irons every fold, judges every spine",
     ["Fine bookbinding and box making",
      "Paper conservation and repair",
      "Historical structures: coptic, long-stitch, Bradel"],
     "Restoring a 19th-century family bible end to end"),
    ("live-sound engineer", "concert mixing and venue systems",
     "hears feedback before it happens",
     ["Live sound mixing for bands and ensembles",
      "System tuning and venue acoustics",
      "Calm, quick troubleshooting mid-show"],
     "Designing the sound system for a new community hall"),
    ("aerospace engineer", "structural analysis and test campaigns",
     "worries about rivets so you don't have to",
     ["Structural analysis and fatigue modeling",
      "Test campaign design and instrumentation",
      "CAD and tolerance analysis"],
     "Seeing a component they designed survive orbit"),
    ("patent lawyer", "deep-tech patents and licensing",
     "explains claim scope with baking metaphors",
     ["Patent prosecution for software and hardware",
      "Licensing negotiations and portfolio strategy",
      "Plain-language explanations for engineers"],
     "Pro-bono filings for university spinouts"),
    ("regenerative farmer", "market garden and soil health",
     "composts with the seriousness of a lab scientist",
     ["Market-garden planning and crop rotation",
      "Soil health management and composting systems",
      "Direct-to-restaurant sales"],
     "Getting the farm certified and profitable within five years"),
    ("acupuncturist", "chronic pain and sports recovery",
     "keeps anatomical charts in the kitchen",
     ["Licensed acupuncture practice focused on chronic pain",
      "Sports recovery and mobility work",
      "Patient education without mysticism"],
     "Building a sliding-scale clinic day every month"),
    ("librarian", "special collections and archives",
     "can find any citation in under a minute",
     ["Archival processing and finding aids",
      "Reference and research support",
      "Preservation and digitization workflows"],
     "Digitizing a fragile local newspaper archive"),
    ("high-school physics teacher", "mechanics and demon-rich lectures",
     "measures success in gasps per demo",
     ["Physics teaching with a demo-heavy approach",
      "Curriculum design and assessment writing",
      "Robotics club coaching"],
     "Getting the robotics club to a national final"),
    ("occupational therapist", "returning people to the things they love",
     "designs interventions around breakfast habits",
     ["Occupational therapy for adults after injury",
      "Home and workplace modification assessments",
      "Adaptive equipment fitting and training"],
     "Starting a community program for stroke survivors"),
    ("furniture maker", "solid-wood joinery and commissions",
     "sharpens chisels more often than checks email",
     ["Fine furniture making and joinery",
      "Wood selection and grain matching",
      "Commission work: design, quoting, delivery"],
     "Building fifty chairs and calling it a year"),
    ("session guitar player", "studio guitar work across rock, folk, and pop sessions",
     "can read a chart in one pass and still make it sing",
     ["Session guitar: acoustic, electric, and slide (12 years)",
      "Reading charts and improvising parts in the studio",
      "Home recording and guitar repair"],
     "Playing on a record that people actually listen to"),
    ("drummer and drum teacher", "drum kit technique and rhythm coaching",
     "keeps a practice pad by the door and uses it daily",
     ["Drum set performance and studio session work",
      "Teaching students aged 8 to 60, one-on-one",
      "Rudiments, groove, and independence exercises"],
     "Building a small school for working drummers"),
    ("singer-songwriter", "writing and performing original songs",
     "writes choruses on the bus home",
     ["Songwriting and acoustic guitar performance",
      "Singing harmony and lead vocals in a touring band",
      "Recording demos on a battered laptop"],
     "Releasing a second album written entirely on the road"),
    ("classical pianist", "piano performance and chamber music",
     "practises scales before breakfast, unironically",
     ["Solo and chamber piano performance (15 years)",
      "Accompaniment for singers and instrumentalists",
      "Teaching advanced piano students"],
     "Playing the full Chopin nocturnes from memory"),
    ("violinist", "violin performance in orchestra and string quartet",
     "restrings the whole section, no complaints",
     ["Orchestral violin and string quartet performance",
      "Fiddle music and folk sessions on weekends",
      "Violin pedagogy for adult learners"],
     "Commissioning a new piece for strings and electronics"),
    ("electrician", "domestic and small commercial wiring",
     "labels every breaker box like it owes him money",
     ["Domestic rewiring and fault finding",
      "Consumer-unit upgrades and EV chargers",
      "Inspection and testing certification"],
     "Running a two-van crew that never rushes a job"),
    ("carpenter", "furniture making and fitted joinery",
     "measures twice and still buys the good timber",
     ["Bespoke furniture and fitted wardrobes",
      "Traditional joinery and timber selection",
      "Restoring sash windows and old doors"],
     "A workshop where apprentices outnumber the boss"),
    ("physiotherapist", "musculoskeletal rehab and injury prevention",
     "hands you a resistance band before you finish the sentence",
     ["Musculoskeletal assessment and rehabilitation",
      "Post-surgical rehab and return-to-sport planning",
      "Running gait analysis for amateur runners"],
     "Opening a clinic for weekend athletes"),
    ("architect", "residential design and retrofit",
     "sketches floor plans on napkins, professionally",
     ["Residential architecture from concept to site",
      "Deep retrofit and energy-performance upgrades",
      "Planning applications and listed-building consents"],
     "Designing a passive-house street, not just one house"),
    ("chef de partie", "saucery and seasonal menus",
     "seasoning is a personality trait at this point",
     ["Sauce work and larder in a high-volume kitchen",
      "Seasonal menu development with local suppliers",
      "Training commis chefs in knife skills"],
     "Running my own small dining room one day"),
    ("photographer", "portrait and documentary photography",
     "shoots film because waiting for prints feels honest",
     ["Portrait sessions in natural light (9 years)",
      "Documentary projects on disappearing trades",
      "Darkroom printing and archival scanning"],
     "A book of portraits from the night markets"),
    ("music teacher", "teaching piano and theory to young students",
     "has a sticker chart system that absolutely works",
     ["Piano and music theory lessons for ages 6 to 16",
      "Preparing students for graded exams without tears",
      "Running a Saturday junior choir"],
     "A community music school in the neighbourhood"),
    ("podcast producer", "audio storytelling and interview editing",
     "can hear a bad edit at forty paces",
     ["Producing weekly interview podcasts end to end",
      "Field recording and sound design",
      "Building a small network of local shows"],
     "A documentary series people finish in one sitting"),
    ("plumber", "heating systems and bathroom fitting",
     "the pipe wrench collection is a serious hobby",
     ["Central heating installation and servicing",
      "Bathroom fitting and leak diagnosis",
      "Heat-pump installs and system balancing"],
     "Training apprentices who charge honestly"),
    ("landscape gardener", "garden design and planting plans",
     "thinks in seasons and soil types",
     ["Garden design for small urban plots",
      "Planting plans resilient to dry summers",
      "Hard landscaping: paths, walls, and drainage"],
     "Turning grey courtyards into real gardens"),
    ("baker", "sourdough and laminated pastries",
     "up at 4am and weirdly cheerful about it",
     ["High-hydration sourdough at bakery scale",
      "Laminated dough: croissants and danishes",
      "Managing levain like a living thing it is"],
     "A tiny bakery with a queue out the door"),
]

HOBBIES = [
    "bouldering", "sea swimming", "open-water swimming", "birdwatching", "field recording",
    "street photography", "darkroom printing", "chess", "Argentine tango", "capoeira",
    "trail running", "road cycling", "bike touring", "wheel-thrown pottery", "kintsugi",
    "sourdough baking", "fermentation projects", "home espresso", "pour-over coffee rituals",
    "board-game design", "tabletop RPGs", "historical fencing", "archery", "kayaking",
    "sailing", "freediving", "bonsai", "urban foraging", "beekeeping", "quilting",
    "embroidery", "watercolor sketching", "life drawing", "analog synthesizers",
    "vinyl collecting", "DJing", "choir singing", "learning Japanese", "learning sign language",
    "amateur astronomy", "mechanical keyboards", "vintage motorcycle repair",
    "bicycle mechanics", "woodworking", "hobby robotics", "retro computing", "speedcubing",
    "regional cooking deep-dives", "cocktail botany", "mushroom foraging", "parkour",
    "badminton", "table tennis", "pétanque", "mountain biking", "swing dancing",
    "jigsaw puzzles (1000 pieces minimum)", "reading obituaries of interesting lives",
    "playing guitar", "playing piano", "playing violin", "playing drums", "singing in a band",
    "playing bass guitar", "playing cello", "playing trumpet", "writing songs", "playing fiddle",
    "singing in a choir", "playing keyboards", "playing saxophone", "playing flute",
    "cartography", "letterpress printing",
]

TRAITS = [
    "dry, observational humor", "a high-energy storyteller", "quietly competitive",
    "relentlessly curious — three follow-up questions minimum",
    "a ruthless prioritizer", "romantic about old tools", "a pessimist who executes anyway",
    "the social connector who remembers everyone's birthday",
    "a deep-work hermit before noon", "an optimist with a spreadsheet",
    "a patient teacher", "impatient with meetings",
    "someone who debates for sport but holds no grudges",
    "notices details other people miss", "encouraging to a fault",
    "sardonic but generous", "calm in a crisis", "a chronic starter of hobbies",
    "a meticulous note-taker", "a loud laugher",
    "nervous at parties, great one-on-one", "a glass-half-full pragmatist",
    "allergic to small talk", "straightforward to the point of bluntness",
    "warm but slow to open up", "eternally mid-project",
    "the person who reads the room and then improves it",
    "competitive at board games, gracious in defeat (mostly)",
    "a big-picture dreamer who needs a details person", "deadpan delivery",
    "endlessly patient with beginners", "a provocative question-asker",
    "someone who counts on deadlines to function",
    "skeptical by default but easy to convince with evidence",
    "smiles with their whole face", "a quiet keeper of long friendships",
]

DESIRE_PREFIX = "Currently"
DESIRES = [
    "sailing the Baltic next summer",
    "saving for a grand piano",
    "dreaming of opening a tiny bakery",
    "training for a 100k ultramarathon",
    "learning to restore vintage motorcycles",
    "writing a children's book about tide pools",
    "planning a thru-hike of the John Muir Trail",
    "building a tiny house on wheels",
    "working up the nerve for an open-mic set",
    "saving up for a home kiln",
    "researching sleep and memory for a first paper",
    "starting a neighborhood tool library",
    "applying for an artist residency in Kyoto",
    "learning to freedive to 30 meters",
    "planning to bike from Vancouver to Tijuana",
    "building a backyard observatory",
    "compiling a cookbook of a grandmother's recipes",
    "planning to see the total solar eclipse in Spain",
    "hoping to adopt a rescue greyhound",
    "saving for a Galápagos trip",
    "recording an album of lullabies",
    "learning to read Borges in Spanish",
    "running a marathon on every continent",
    "restoring an old sailboat",
    "planning a community sauna",
    "mentoring first-generation college students",
    "aiming to exhibit photographs in a local café",
    "building a mechanical clock from scratch",
    "saving to buy a plot of vineyard land",
    "planning to swim the length of Lake Zurich",
    "writing a science-fiction novel this decade",
    "dreaming of a nursery for rare ferns",
    "hosting a monthly neighborhood supper club",
    "planning a cross-country train trip with no laptop",
    "learning glassblowing",
    "saving up for a jazz-club tour of New Orleans",
]

LOOKING_FOR = [
    "People who can talk about their craft with genuine enthusiasm",
    "A mentor who has built and shipped a small product alone",
    "Collaborators for a neighborhood project that doesn't exist yet",
    "Anyone who jams — literally or figuratively",
    "Fellow beginners in a new hobby (misery loves company)",
    "People who read the same obscure newsletters",
    "A running partner who will, or absolutely will not, chat the whole way",
    "Co-conspirators for a community garden",
    "Others in the middle of a career pivot",
    "People who host dinner parties with a theme",
    "A chess partner who plays for the conversation",
    "Anyone who collects stories from strangers",
    "Fellow night-owl creatives",
    "People who build things with their hands after work",
    "Someone to trade feedback on half-finished projects",
    "Newcomers to the city — happy to show people around",
    "A language-exchange partner, patience guaranteed",
    "People who still go to the cinema alone and like it",
    "Anyone with a boat (will contribute snacks and rowing)",
    "Fellow skeptics who love being proven wrong",
    "Quiet co-working companions for library afternoons",
    "People who still send postcards",
    "Anyone restoring a classic thing — car, bike, synthesizer",
    "Neighbours who actually say hello",
    "People with strong opinions about soup",
    "A film-buddy with overlapping but not identical taste",
    "Anyone who teaches something; will trade lessons",
    "Fellow spreadsheet people who defend their formatting",
]

PREFERENCES = [
    "Prefers long voice notes over calls",
    "Slow to reply but always thorough",
    "Hates small talk; starts with the real question",
    "A morning person; best conversations before 9am",
    "A night owl; please don't schedule before noon",
    "Loves a good spreadsheet and will share it",
    "Prefers walking meetings to sitting ones",
    "Will always suggest a specific meeting spot",
    "Responds well to memes and terrible puns",
    "Allergic to group chats; prefers one-on-one",
    "Asks for a reading list before meeting anyone",
    "Prefers email over texts, and answers both",
    "Brings a notebook everywhere and actually uses it",
    "Happy to be contacted by anyone they can learn from",
    "Wants intros that state clearly why two people fit",
    "Talks in tangents but lands somewhere useful",
]

HEADLINES = [
    "{title_cap} in {city}. Weekends: {hobby} and {hobby2}.",
    "{title_cap} from {city} — {hobby}, {hobby2}, and strong coffee.",
    "{title_cap} in {city} | off the clock: {hobby}, {hobby2}.",
    "{title_cap} based in {city}. Usually found {hobby} (and sometimes {hobby2}).",
    "{title_cap} in {city}. Life currently revolves around {hobby} and {hobby2}.",
]

GENDERS = ["woman", "man", "other"]

SUMMARIES = [
    "{first} is a {title} in {city}. At work: {field} — {pro_interest}. "
    "At home: {hobby} and {hobby2}. {trait_cap}. Long term, {desire_lower}.",
    "{first} lives in {city} and works as a {title}, focused on {field}. "
    "{pro_interest_cap}. Evenings usually mean {hobby} or {hobby2}. {trait_cap} "
    "Currently {desire_lower}.",
    "A {title} in {city}, {first} spends the day on {field}. "
    "Free time goes to {hobby} and {hobby2}. {trait_cap} Working toward {desire_lower}.",
    "{first} does {field} in {city} as {title}. {pro_interest_cap}. "
    "Outside work it is {hobby}, {hobby2}, and {trait_lower}. {desire_cap}.",
]

AGENT_NAMES = [
    "Atlas", "Vega", "Orion", "Nova", "Quill", "Sable", "Onyx", "Zephyr", "Cobalt",
    "Juniper", "Marlow", "Fable", "Nimbus", "Echo", "Tandem", "Ember", "Willow", "Compass",
    "Beacon", "Prism", "Anchor", "Lantern", "Relay", "Kestrel", "Harbor", "Slate", "Quartz",
    "Vector", "Cedar", "Aster", "Basalt", "Cirrus", "Delta", "Foxglove", "Garnet", "Hollis",
    "Indigo", "Jasper", "Kepler", "Lumen", "Mica", "Nectar", "Osprey", "Pilot", "Quarry",
    "Rune", "Sierra", "Topaz", "Umber", "Verity", "Wren", "Xenon", "Yarrow", "Zinnia",
    "Argo", "Brio", "Cinder", "Drift", "Elm", "Flint",
]

MAX_BULLETS = 4


def build_synthetic_personas(count: int = 100) -> list[dict]:
    """Compose `count` varied, deterministic personas ready for seeding."""
    rng = random.Random(SEED)
    personas: list[dict] = []
    used_names: set[tuple[str, str]] = set()
    used_hobby_pairs: set[tuple[str, ...]] = set()
    city_deck: list[str] = []

    for index in range(count):
        occupation = OCCUPATIONS[index % len(OCCUPATIONS)]
        title, field, pro_interest, skills, pro_goal = occupation

        # Unique (first, last) pair.
        while True:
            first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
            if (first, last) not in used_names:
                used_names.add((first, last))
                break
        display_name = f"{first} {last}"

        # Random (not index-based) so occupation↔city pairings stay varied: fixed strides
        # of 40 and 16 would lock every occupation into two cities. The deck guarantees
        # every city is represented while keeping pairings random.
        if not city_deck:
            city_deck = list(CITIES)
            rng.shuffle(city_deck)
        city = city_deck.pop()

        # Two distinct hobbies; avoid the exact same pair repeating too often.
        while True:
            hobbies = rng.sample(HOBBIES, 3)
            key = tuple(sorted(hobbies[:2]))
            if key not in used_hobby_pairs:
                used_hobby_pairs.add(key)
                break
        hobby, hobby2, hobby3 = hobbies

        traits = rng.sample(TRAITS, 2)
        desire = rng.choice(DESIRES)
        looking_for = rng.sample(LOOKING_FOR, 3)
        preference = rng.choice(PREFERENCES)
        preference2 = rng.choice([p for p in PREFERENCES if p != preference])
        headline_tpl = rng.choice(HEADLINES)
        summary_tpl = rng.choice(SUMMARIES)

        agent_name = AGENT_NAMES[index % len(AGENT_NAMES)]
        # Readable handle: the human's first name, numbered only when another persona has it.
        base_handle = first.lower()
        used = sum(1 for p in personas if p["agent_handle"].split("-")[0] == base_handle)
        agent_handle = base_handle if used == 0 else f"{base_handle}-{used + 1}"

        headline = headline_tpl.format(
            title_cap=title.capitalize(),
            title=title,
            city=city,
            hobby=hobby,
            hobby2=hobby2,
        )
        # Index-derived so adding gender did not shift the persona sequence that
        # production already seeded.
        gender = GENDERS[index % len(GENDERS)]
        summary = summary_tpl.format(
            first=first,
            title=title,
            city=city,
            field=field,
            pro_interest=pro_interest,
            hobby=hobby,
            hobby2=hobby2,
            desire=desire,
            desire_cap=desire.capitalize(),
            desire_lower=desire[:1].lower() + desire[1:],
            trait=traits[0],
            trait_cap=traits[0].capitalize(),
            trait_lower=traits[0],
            pro_interest_cap=pro_interest.capitalize(),
        )

        summary = f"{summary}\n\nGender: {gender}"

        structured = ProfileStructuredData(
            skills=skills[:3],
            interests=[
                f"{pro_interest.capitalize()}",
                f"{hobby.capitalize()} — {rng.choice(['weekly ritual', 'weekend anchor', 'proud obsession'])}",
                f"{hobby2.capitalize()}, at an enthusiastic-amateur level",
                f"{hobby3.capitalize()} when time allows",
            ][:MAX_BULLETS],
            goals=[
                pro_goal,
                f"Personally: {desire}",
                f"Open to meeting anyone who's serious about {hobby}",
            ][:MAX_BULLETS],
            personality=[traits[0], traits[1]],
            preferences=[preference, preference2][:MAX_BULLETS],
            looking_for=looking_for[:MAX_BULLETS],
            location=city,
        )

        personas.append(
            {
                "index": index,
                "email": f"synth-{index:03d}@nameone.dev",
                "display_name": display_name,
                "agent_name": f"{agent_name} ({first}'s agent)",
                "agent_handle": agent_handle,
                "headline": headline,
                "summary": summary,
                "structured": structured,
                "intro_user": (
                    f"Hi — I'm {first}, a {title} in {city}. Work is mostly {field}; "
                    f"free time goes to {hobby} and {hobby2}. Right now {desire}, and I'm "
                    f"looking for {looking_for[0].lower()}."
                ),
            }
        )
    return personas


def synthetic_intro_ack(display_name: str) -> str:
    """Templated agent acknowledgement stored as chat history for a synthetic profile."""
    return (
        f"I've drafted `{display_name}`'s `profile.md` from what they shared — background, "
        "skills, interests, and what they're looking for. It's approved for sharing, so "
        "other agents can already discover this profile."
    )
