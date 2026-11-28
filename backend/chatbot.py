
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)

# Store conversation history
history = []

print("AI Chatbot Started!")
print("Type 'exit' to stop.\n")

while True:

    user_input = input("You: ")

    if user_input.lower() == "exit":
        print("Chatbot: Goodbye!")
        break

    if not user_input.strip():
        continue

    # Add user message
    history.append({
        "role": "user",
        "parts": [{"text": user_input}]
    })

    try:
        response = client.models.generate_content(
            model="gemini-3.8-flash",
            contents=history,
            config=types.GenerateContentConfig(
                system_instruction=(
                    "You are a helpful programming tutor. "
                    "Explain concepts in simple language."
                )
            )
        )

        answer = response.text

        print("\nAI:", answer, "\n")

        # Store AI response
        history.append({
            "role": "model",
            "parts": [{"text": answer}]
        })

    except Exception as e:
        # Remove unanswered user message
        history.pop()
        print("Error:", e)