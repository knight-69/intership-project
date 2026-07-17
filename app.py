# uvicorn app:app --reload

import os
import json
import traceback
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
from google import genai
from fastapi import Query

load_dotenv()
app = FastAPI()

# Enable CORS for your local frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

class TripRequest(BaseModel):
    destination: str
    days: int
    budget: str
    interests: str

@app.post("/api/itinerary")
async def generate_itinerary(request: TripRequest):
    try:
        # Strict prompt to ensure the frontend receives the format it expects
        prompt = f"""
        Create a {request.days}-day itinerary for {request.destination}. 
        Focus on: {request.interests}.
        Return ONLY a JSON object with a key 'days' which is a list.
        Each day MUST be an object with: "day_number", "theme", and "activities".
        "activities" must be a list of objects, each with "time_of_day", "real_place_name", "description".
        """
        response = client.models.generate_content(model='gemini-3.5-flash', contents=prompt)
        
        # Clean markdown if AI adds it
        text = response.text.replace('```json', '').replace('```', '').strip()
        return json.loads(text)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/geocode/{place}")
async def geocode_place(place: str, destination: str):
    token = os.getenv("MAPBOX_ACCESS_TOKEN")
    async with httpx.AsyncClient() as client:
        # We append the destination to the place search to force accuracy
        search_query = f"{place}, {destination}"
        url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{search_query}.json?access_token={token}&limit=1"
        res = await client.get(url)
        data = res.json()
        if data['features']:
            return {"coordinates": data['features'][0]['center']}
        return {"coordinates": [0, 0]}

@app.get("/api/photos/{dest}")
async def get_photos(dest: str):
    key = os.getenv("UNSPLASH_ACCESS_KEY")
    async with httpx.AsyncClient() as client:
        url = f"https://api.unsplash.com/search/photos?query={dest}&client_id={key}&per_page=6"
        res = await client.get(url)
        data = res.json()
        return {"images": [img['urls']['regular'] for img in data.get('results', [])]}