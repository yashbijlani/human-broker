"""Deterministic synthetic network. Run from apps/api: python ../../db/seed/seed.py"""
import asyncio, hashlib, math, random, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[2] / "apps/api"))
from sqlalchemy import delete
from app.core.database import SessionLocal, create_schema
from app.core.security import hash_password
from app.domain.types import FactSource, PolicyLevel, VerificationLevel, Visibility
from app.models.entities import Conversation, ConversationMember, InteractionPolicy, MemoryItem, Message, PersonFact, PersonModel, Profile, Relationship, SearchProjection, User

random.seed(4217)
PASSWORD_HASH = None
FIRST = ["Aarav","Aisha","Arjun","Diya","Ishaan","Kavya","Maya","Neel","Nisha","Priya","Rahul","Rina","Sam","Tara","Vikram","Zoya","Elena","Jonah","Luis","Mei"]
LAST = ["Rao","Shah","Menon","Iyer","Patel","Gupta","Singh","Kapoor","Das","Bose","Kim","Garcia"]
JOBS = [
("Plumber",["residential plumbing","emergency repairs","pipe fitting"]),
("Electrician",["residential wiring","solar installation"]),
("Computer vision engineer",["computer vision","real-time systems","Python","robotics"]),
("AI infrastructure engineer",["AI infrastructure","distributed systems","developer tools"]),
("Product designer",["product design","prototyping","freelance"]),
("Angel investor",["AI infrastructure","developer tools","seed investing"]),
("Hardware engineer",["hardware prototyping","semiconductor manufacturing","CAD"]),
("Photographer",["product photography","studio lighting","freelance"]),
("Musician",["metal","guitar","live performance","chess"]),
("Founder",["SaaS","fundraising","product launches"]),
("Product manager",["product strategy","B2B SaaS"]),
("Marketer",["growth marketing","developer tools"]),
]
CITIES=["Bangalore","Bangalore","Mumbai","Delhi","Pune","London","San Francisco","Singapore"]
SPECIAL = [
("alice@example.test","Alice Rao","Founder building unusual AI products","Bangalore",["AI infrastructure","hardware prototypes","chess","metal"],{}),
("investor@example.test","Maya Shah","Angel investor in technical founders","Bangalore",["AI infrastructure","developer tools","seed investing"],{}),
("plumber@example.test","Arjun Pipes","Licensed residential plumber","Bangalore",["residential plumbing","available this week","central Bangalore"],{"service_inquiries":PolicyLevel.EVERYONE}),
("engineer@example.test","Rina Menon","Real-time computer vision engineer","Bangalore",["computer vision","real-time systems","shipped robotics prototypes"],{}),
("musician@example.test","Sam Bose","Guitarist and weird-project builder","Bangalore",["metal","chess","technology","building weird projects"],{"dating_introductions":PolicyLevel.EVERYONE}),
("designer@example.test","Tara Iyer","Independent product designer","Pune",["product design","freelance","available this week"],{}),
("private@example.test","Private Person","Researcher","London",["privacy research"],{"profile_discoverability":PolicyLevel.NOBODY,"search":PolicyLevel.NOBODY}),
("alex@example.test","Alex Mercer","High-profile technology founder","San Francisco",["technology founder","AI infrastructure"],{"professional_introductions":PolicyLevel.NOBODY,"dating_introductions":PolicyLevel.NOBODY,"service_inquiries":PolicyLevel.NOBODY,"business_inquiries":PolicyLevel.NOBODY,"unsolicited_dms":PolicyLevel.NOBODY,"contact_information_disclosure":PolicyLevel.NOBODY,"mutual_connection_introductions":True}),
("mutual@example.test","Neel Das","Selective manufacturing expert","Bangalore",["semiconductor manufacturing","hardware"],{"professional_introductions":PolicyLevel.MUTUALS}),
("dating@example.test","Zoya Singh","Musician and chess player","Mumbai",["metal","chess","guitar"],{"dating_introductions":PolicyLevel.EVERYONE,"professional_introductions":PolicyLevel.NOBODY}),
("professional@example.test","Vikram Gupta","Security consultant","Delhi",["security consulting","professional networking"],{"dating_introductions":PolicyLevel.NOBODY,"professional_introductions":PolicyLevel.EVERYONE}),
("sparse@example.test","Sparse Profile","Builder","Bangalore",["shipped three computer vision prototypes","available this week"],{}),
]

def local_embedding(text):
    vector=[0.0]*64
    for token in re.findall(r"[a-z0-9]+",text.lower()): vector[int.from_bytes(hashlib.sha256(token.encode()).digest()[:2],"big")%64]+=1
    norm=math.sqrt(sum(value*value for value in vector)) or 1
    return [value/norm for value in vector]

def uid(email):
    import uuid
    return uuid.uuid5(uuid.NAMESPACE_URL, "human-broker:"+email)

async def main():
    global PASSWORD_HASH
    await create_schema(); PASSWORD_HASH=hash_password("demo-password")
    async with SessionLocal() as db:
        # Safe for the dedicated demo database.
        for table in reversed(__import__("app.models",fromlist=["Base"]).Base.metadata.sorted_tables): await db.execute(delete(table))
        people=list(SPECIAL)
        for i in range(108):
            role,skills=JOBS[i%len(JOBS)]; name=f"{FIRST[i%len(FIRST)]} {LAST[(i*7)%len(LAST)]}"
            people.append((f"person{i:03}@example.test",name,role,CITIES[i%len(CITIES)],skills,{}))
        users=[]
        for i,(email,name,headline,city,skills,overrides) in enumerate(people):
            user=User(id=uid(email),email=email,password_hash=PASSWORD_HASH,verification_level=VerificationLevel.EMAIL if i%4 else VerificationLevel.PROFESSION); users.append(user); db.add(user)
            # These models intentionally do not define ORM relationships. Flush
            # the parent first so SQLAlchemy cannot schedule FK dependents ahead
            # of the user row in the same unit of work.
            await db.flush()
            db.add(Profile(user_id=user.id,display_name=name,headline=headline,bio=f"{headline}. Interested in thoughtful, consent-based connections.",city=city,country="IN" if city in CITIES[:5] else "US",contact_email=email,contact_phone="+00-private-demo"))
            db.add(PersonModel(user_id=user.id,summary=headline,professional={"role":headline},goals=["Meet relevant people"],current_context={"availability":"this week" if i%3==0 else "unknown"}))
            policy={"user_id":user.id}; policy.update(overrides); db.add(InteractionPolicy(**policy))
            facts=[]
            service_terms={"residential plumbing","emergency repairs","pipe fitting","residential wiring","solar installation","available this week","central Bangalore","product photography","studio lighting"}
            dating_terms={"metal","chess","guitar","technology","building weird projects","live performance"}
            for n,skill in enumerate(skills):
                visibility = Visibility.DATING if skill in dating_terms else Visibility.SERVICE if skill in service_terms else Visibility.PROFESSIONAL
                fact=PersonFact(user_id=user.id,key=f"skill.{n}",value=skill,category="capability" if n<3 else "interest",source_type=FactSource.EXPLICIT,source_ref="seed",confidence=.95,visibility=visibility); db.add(fact); await db.flush(); facts.append(fact)
            for projection in (Visibility.PUBLIC,Visibility.PROFESSIONAL,Visibility.SERVICE,Visibility.DATING):
                visible=[f for f in facts if f.visibility in (Visibility.PUBLIC,projection)]
                document=" ".join([headline,city,*[f.value for f in visible]])
                db.add(SearchProjection(user_id=user.id,projection_type=projection,document=document,attributes={"fact_ids":[str(f.id) for f in visible],"city":city},embedding=local_embedding(document)))
        # Alice connects to a broker who connects to selective Neel: simulated second-degree path.
        db.add_all([Relationship(from_user_id=uid("alice@example.test"),to_user_id=users[1].id,relationship_type="connected"),Relationship(from_user_id=users[1].id,to_user_id=uid("mutual@example.test"),relationship_type="connected")])
        db.add_all([
            MemoryItem(user_id=uid("alice@example.test"),content="Interested in AI infrastructure and unusual hardware projects",memory_type="explicit",source="onboarding",confidence=.95,visibility=Visibility.PRIVATE,status="active"),
            MemoryItem(user_id=uid("alice@example.test"),content="Prefers builders with evidence of shipping real products",memory_type="explicit",source="profile_edit",confidence=.95,visibility=Visibility.PRIVATE,status="active"),
        ])
        # A real seeded inbox makes Broker message ranking demonstrable.
        for sender_email,content in [
            ("engineer@example.test","Would you like to collaborate on the computer vision prototype? I can meet tomorrow."),
            ("investor@example.test","I reviewed your AI infrastructure idea. Can you send the architecture brief this week?"),
            ("designer@example.test","Thanks for the introduction — here are the three design references we discussed."),
        ]:
            conversation=Conversation(kind="dm",metadata_={"seeded":True}); db.add(conversation); await db.flush()
            db.add_all([ConversationMember(conversation_id=conversation.id,user_id=uid("alice@example.test")),ConversationMember(conversation_id=conversation.id,user_id=uid(sender_email)),Message(conversation_id=conversation.id,sender_id=uid(sender_email),content=content,status="delivered")])
        await db.commit(); print(f"Seeded {len(people)} fictional users. Password: demo-password")
if __name__ == "__main__": asyncio.run(main())
