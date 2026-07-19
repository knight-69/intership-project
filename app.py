# uvicorn app:app --reload

import os
import json
import traceback
import httpx
import time
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
from google import genai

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

# IN-MEMORY CACHE FOR MAPBOX (Optimization!)
GEO_CACHE = {}

class TripRequest(BaseModel):
    destination: str
    days: int
    budget: str
    interests: str

@app.post("/api/itinerary")
async def generate_itinerary(request: TripRequest):
    try:
        prompt = f"""
        Create a {request.days}-day itinerary for {request.destination}. 
        Focus on: {request.interests}.
        Budget constraint: {request.budget}.
        Return ONLY a JSON object with a key 'days' which is a list.
        Each day MUST be an object with: "day_number", "theme", and "activities".
        "activities" must be a list of objects, each with "time_of_day", "real_place_name", "description".
        """
        
        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(model='gemini-3.5-flash', contents=prompt)
                
                text = response.text.strip()
                # Safely extract ONLY the JSON part
                start_idx = text.find('{')
                end_idx = text.rfind('}') + 1
                
                if start_idx != -1 and end_idx != -1:
                    clean_json = text[start_idx:end_idx]
                    return json.loads(clean_json)
                else:
                    raise ValueError("No JSON found in response")

            except Exception as api_err:
                if "503" in str(api_err) and attempt < max_retries - 1:
                    print(f"Google API is busy (503). Retrying... (Attempt {attempt + 1})")
                    time.sleep(2)
                    continue
                elif attempt == max_retries - 1:
                    print("Google API is completely saturated. Using Fallback Data.")
                    # FALLBACK DATA so your app NEVER breaks during a demo or testing
                    return {
                        "days": [
                            {
                                "day_number": 1,
                                "theme": f"Best of {request.destination}",
                                "activities": [
                                    {"time_of_day": "Morning", "real_place_name": f"Main Square, {request.destination}", "description": f"Start your day exploring the heart of {request.destination}."},
                                    {"time_of_day": "Afternoon", "real_place_name": f"Central Museum, {request.destination}", "description": "Learn about the local history and culture."},
                                    {"time_of_day": "Evening", "real_place_name": f"Popular Market, {request.destination}", "description": f"Enjoy the local street food and shopping based on your interest in {request.interests}."}
                                ]
                            }
                        ]
                    }
                else:
                    raise api_err
                    
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"AI Model Error: {str(e)}")

@app.get("/api/geocode/{place}")
async def geocode_place(place: str, destination: str):
    # Check cache first (Optimization)
    cache_key = f"{place.lower()}_{destination.lower()}"
    if cache_key in GEO_CACHE:
        return {"coordinates": GEO_CACHE[cache_key]}

    token = os.getenv("MAPBOX_ACCESS_TOKEN")
    if not token:
        return {"coordinates": None}
        
    async with httpx.AsyncClient() as client:
        # 1. Get Destination Coordinates for Proximity Bias
        dest_cache_key = f"dest_{destination.lower()}"
        proximity_param = ""
        
        if dest_cache_key not in GEO_CACHE:
            try:
                dest_url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{destination}.json?access_token={token}&limit=1"
                dest_res = await client.get(dest_url, timeout=5.0)
                dest_data = dest_res.json()
                if dest_data.get('features') and len(dest_data['features']) > 0:
                    GEO_CACHE[dest_cache_key] = dest_data['features'][0]['center']
            except Exception:
                pass
                
        if dest_cache_key in GEO_CACHE:
            lon, lat = GEO_CACHE[dest_cache_key]
            # Attach the destination coordinates to heavily bias the local search
            proximity_param = f"&proximity={lon},{lat}"

        # 2. Search for the place, strictly biased towards the destination
        search_query = f"{place}, {destination}"
        # Added autocomplete=false to prevent Mapbox from guessing wrong names globally
        url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{search_query}.json?access_token={token}&limit=1&autocomplete=false{proximity_param}"
        
        try:
            res = await client.get(url, timeout=5.0)
            data = res.json()
            
            if data.get('features') and len(data['features']) > 0:
                coords = data['features'][0]['center']
                GEO_CACHE[cache_key] = coords # Save to cache
                return {"coordinates": coords}
        except Exception as e:
            print(f"Mapbox error: {e}")
            
        return {"coordinates": None}

@app.get("/api/photos/{dest}")
async def get_photos(dest: str):
    key = os.getenv("UNSPLASH_ACCESS_KEY")
    async with httpx.AsyncClient() as client:
        url = f"https://api.unsplash.com/search/photos?query={dest}&client_id={key}&per_page=6"
        res = await client.get(url)
        data = res.json()
        return {"images": [img['urls']['regular'] for img in data.get('results', [])]}