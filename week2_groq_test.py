import os
from dotenv import load_dotenv
from groq import Groq

load_dotenv()  # reads .env into environment variables

api_key = os.getenv("GROQ_API_KEY")
if not api_key:
    raise SystemExit("GROQ_API_KEY is missing. Check your .env file.")

client = Groq(api_key=api_key)
resp = client.chat.completions.create(
    model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
    messages=[{"role": "user", "content": "Reply with the single word: ready"}],
    temperature=0,
    max_tokens=300,
    reasoning_effort="low",
)
print(resp.choices[0].message.content)