import asyncio
from app.seed import run_seed

if __name__ == "__main__":
    asyncio.run(run_seed(force_reset=True))
    print("Seeded Human Broker MVP demo users and profiles successfully.")
