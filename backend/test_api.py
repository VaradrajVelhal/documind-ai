
import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)

print("Checking available Gemini models...", flush=True)

try:
    models = client.models.list()

    for model in models:
        if "flash" in model.name.lower():
            print(model.name)

except Exception as e:
    print(type(e).__name__, e)
