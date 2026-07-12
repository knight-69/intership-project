import os
import json
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
import google.generativeai as genai

# Load environment variables from the .env file
load_dotenv()

# Retrieve API keys securely
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY")
MAPBOX_ACCESS_TOKEN = os.getenv("MAPBOX_ACCESS_TOKEN")

# Initialize Gemini AI
if not GEMINI_API_KEY:
    raise ValueError("GEMINI_API_KEY is missing from the .env file.")
genai.configure(api_key=GEMINI_API_KEY)
# We use gemini-1.5-flash for fast, structured responses
model = genai.GenerativeModel('gemini-1.5-flash')

# Initialize FastAPI app
app = FastAPI(title="Smart Travel API")

# Configure CORS to allow your HTML frontend to communicate with this backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, change this to your frontend's actual domain
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------
# Pydantic Models for Data Validation
# ---------------------------------------------------------
class ItineraryRequest(BaseModel):
    destination: str
    days: int
    budget: str
    interests: str

# ---------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------

@app.post("/api/itinerary")
async def generate_itinerary(request: ItineraryRequest):
    """
    Generates a structured travel itinerary using the Gemini API.
    We instruct the LLM to return strict JSON so the frontend can easily parse it.
    """
    prompt = f"""
    You are an expert, local travel planner for {request.destination}.
    Create a {request.days}-day travel itinerary suitable for a {request.budget} budget.
    The traveler's specific interests are: {request.interests}.

    CRITICAL INSTRUCTION: You MUST return ONLY a raw, valid JSON object. Do not include markdown formatting like ```json or any conversational text.

    The JSON MUST follow this exact structure:
    {{
      "destination": "{request.destination}",
      "budget": "{request.budget}",
      "days": [
        {{
          "day_number": 1,
          "theme": "A short descriptive theme for the day",
          "activities": [
            {{
              "time_of_day": "Morning",
              "real_place_name": "Name of a specific, real-world place (e.g., 'Eiffel Tower', NOT 'A local cafe')",
              "description": "A short, engaging description of what to do there."
            }}
          ]
        }}
      ]
    }}
    Ensure every "real_place_name" is a specific, verifiable location that can be found on a map.
    """

    try:
        # Generate the response
        response = model.generate_content(prompt)
        response_text = response.text.strip()
        
        # Sometimes the LLM includes markdown backticks despite instructions. Clean them.
        if response_text.startswith("```json"):
            response_text = response_text[7:]
        if response_text.endswith("```"):
            response_text = response_text[:-3]

        # Parse the string into a Python dictionary
        itinerary_data = json.loads(response_text)
        return itinerary_data

    except json.JSONDecodeError as e:
        print(f"Failed to parse JSON from AI: {response.text}")
        raise HTTPException(status_code=500, detail="The AI failed to generate valid JSON.")
    except Exception as e:
        print(f"Error generating itinerary: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/photos/{destination}")
async def get_photos(destination: str):
    """
    Fetches high-quality images of the destination using the Unsplash API.
    """
    if not UNSPLASH_ACCESS_KEY:
        raise HTTPException(status_code=500, detail="Unsplash API key is missing.")

    url = "https://api.unsplash.com/search/photos"
    params = {
        "query": f"{destination} landmarks travel",
        "orientation": "landscape",
        "per_page": 6,
        "client_id": UNSPLASH_ACCESS_KEY
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            
            # Extract just the raw image URLs
            image_urls = [result["urls"]["regular"] for result in data.get("results", [])]
            return {"images": image_urls}
            
    except httpx.HTTPStatusError as e:
        print(f"Unsplash API Error: {e}")
        raise HTTPException(status_code=502, detail="Failed to fetch images from Unsplash.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/geocode/{place_name}")
async def geocode_place(place_name: str):
    """
    Translates a real-world place name into exact GPS coordinates using the Mapbox API.
    """
    if not MAPBOX_ACCESS_TOKEN:
        raise HTTPException(status_code=500, detail="Mapbox token is missing.")

    # Using the standard Mapbox Geocoding endpoint
    url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{place_name}.json"
    params = {
        "access_token": MAPBOX_ACCESS_TOKEN,
        "limit": 1
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            
            if data.get("features") and len(data["features"]) > 0:
                # Mapbox returns coordinates as [longitude, latitude]
                coords = data["features"][0]["center"]
                return {"coordinates": coords}
            else:
                raise HTTPException(status_code=404, detail="Location not found.")
                
    except httpx.HTTPStatusError as e:
        print(f"Mapbox API Error: {e}")
        raise HTTPException(status_code=502, detail="Failed to geocode location.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# Root endpoint for health check
@app.get("/")
def read_root():
    return {"message": "Smart Travel API is running!"}