
from pydantic import BaseModel
from google import genai
from google.genai import types
from dotenv import load_dotenv
import os

load_dotenv()

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)

class ReviewAnalysis(BaseModel):
    sentiment: str
    main_reason: str
    suggested_improvement: str

response = client.models.generate_content(
    model="gemini-3.5-flash",
    contents="""
    Analyze this review:

    'The laptop performance is excellent,
    but the battery drains very quickly.'

    """,
    config=types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=ReviewAnalysis
    )
)

result = ReviewAnalysis.model_validate_json(response.text)

print(result.model_dump_json(indent=2))
