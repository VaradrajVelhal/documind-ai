
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=types.HttpOptions(timeout=30000)
)

print("Sending request...", flush=True)

try:
    response = client.models.generate_content(
        model="gemini-3.5-flash",
        contents="Explain geni ai in simple words."
    )

    print("\nAI RESPONSE:")
    print(response.text)

except Exception as e:
    print("\nERROR:", type(e).__name__)
    print(e)
