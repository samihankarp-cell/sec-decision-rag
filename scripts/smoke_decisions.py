"""Step 0 smoke test: one Decisions API call with two yes/no questions.

Proves the key works and shows the response shape (probability + confidence).
Run: uv run python scripts/smoke_decisions.py
"""
import os
import time

from dotenv import load_dotenv
from google import genai

load_dotenv()
# Decisions only exists on v1beta; the SDK defaults to v1 and gets a 404.
client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    http_options={"api_version": "v1beta"},
)

passage = (
    "Apple Inc. reported total net sales of $394.3 billion for fiscal 2022, "
    "up from $365.8 billion in fiscal 2021."
)
question = "What were Apple's net sales in fiscal 2022?"

start = time.perf_counter()
resp = client.decisions.create(
    model="gemini-decision-1",
    input=f"Question: {question}\n\nPassage: {passage}",
    questions={
        "answers_it": {"type": "noul", "instructions": "Does the passage answer the question?"},
        "about_microsoft": {"type": "noul", "instructions": "Is the passage about Microsoft?"},
    },
)
ms = (time.perf_counter() - start) * 1000

for name, ans in resp.answers.items():
    print(f"{name:16s} yes-probability={ans.noul:.2f}  confidence={ans.confidence:.2f}")
print(f"round trip: {ms:.0f} ms")
