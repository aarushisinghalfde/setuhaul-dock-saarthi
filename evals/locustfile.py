"""Load test: drivers sending delay messages and browsing options at the same time (the brief's 35-truck spike).

    $env:LOAD_DRIVERS = "DRV013:XW76NV,DRV006:UQHRVJ,DRV014:GZCBYH,DRV012:8PCUK5,DRV010:DN6NWJ"
    locust -f evals/locustfile.py --host https://<api> --headless -u 20 -r 2 -t 3m --csv results/load
Each simulated driver signs in once, then every 20-40 s sends a message and reads its trip. No holds or bookings.
Watch: failure rate, p95 of POST /api/driver/messages (API Gateway cuts at 30 s), Supabase connection errors.
"""
import itertools
import os
import random
import uuid

from locust import HttpUser, between, task

CREDS = itertools.cycle([c.split(":", 1) for c in os.environ.get("LOAD_DRIVERS", "").split(",") if ":" in c] or [("", "")])
TEXTS = ["Traffic jam, reaching around 12:10", "Running 30 min late", "dhaba pe ruka hu, 12:30 tak aaunga",
         "ट्रैफिक है, 12 बजे तक पहुँचूँगा", "any slot after 1 pm?", "what time is my slot?"]


class Driver(HttpUser):
    wait_time = between(20, 40)

    def on_start(self):
        did, code = next(CREDS)
        r = self.client.post("/api/auth/driver/signin", json={"driver_id": did, "booking_code": code}, name="signin")
        self.h = {"Authorization": f"Bearer {r.json().get('access_token', '')}"} if r.ok else {}

    @task(3)
    def message(self):
        self.client.post("/api/driver/messages", json={"text": random.choice(TEXTS)}, name="POST messages",
                         headers={**self.h, "Idempotency-Key": str(uuid.uuid4())})

    @task(1)
    def trip(self):
        self.client.get("/api/driver/trip", headers=self.h, name="GET trip")
