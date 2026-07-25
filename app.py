

import os
import json
import traceback
import httpx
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

# IN-MEMORY CACHE FOR MAPBOX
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
        
        try:
            # TRY TO USE THE REAL AI FIRST
            response = client.models.generate_content(
                model='gemini-3.5-flash', 
                contents=prompt
            )
            text = response.text.strip()
            
            # Parse the JSON out of the AI's response
            start_idx = text.find('{')
            end_idx = text.rfind('}') + 1
            if start_idx != -1 and end_idx != -1:
                clean_json = text[start_idx:end_idx]
                return json.loads(clean_json)
            else:
                raise ValueError("No JSON found in response")

        except Exception as api_err:
            # 🚨 CIRCUIT BREAKER: IF QUOTA IS HIT OR SERVER IS BUSY, USE DYNAMIC FALLBACK
            print(f"AI Unavailable ({api_err}). Serving Dynamic Fallback Data.")
            
            fallback_days = []
            templates = [
                {"theme": "Arrival & City Highlights", "acts": [
                    ("Morning", "City Center Plaza", "Start your day exploring the heart of the city."),
                    ("Afternoon", "National History Museum", "Learn about the local history and culture."),
                    ("Evening", "Popular Market", f"Enjoy the local street food and shopping based on your interest in {request.interests}.")
                ]},
                {"theme": "Art, Culture & Scenic Views", "acts": [
                    ("Morning", "Botanical Gardens", "Enjoy a peaceful morning walk among native flora."),
                    ("Afternoon", "Modern Art Gallery", "Discover contemporary masterpieces and local artists."),
                    ("Evening", "Riverside Promenade", "Relax with a scenic sunset view and a hearty dinner.")
                ]},
                {"theme": "Hidden Gems & Local Life", "acts": [
                    ("Morning", "Historic Fort Ruins", "Step back in time visiting ancient architectural remains."),
                    ("Afternoon", "Artisan Craft District", "Shop for unique souvenirs and watch artisans at work."),
                    ("Evening", "Rooftop Lounge", "Celebrate your trip with panoramic night views of the city.")
                ]}
            ]

            # Dynamically build the exact number of days requested
            for d in range(1, request.days + 1):
                t = templates[(d - 1) % len(templates)] # Loop through templates
                activities = []
                for time, place, desc in t["acts"]:
                    activities.append({
                        "time_of_day": time,
                        "real_place_name": f"{place}, {request.destination}",
                        "description": desc
                    })

                fallback_days.append({
                    "day_number": d,
                    "theme": f"{t['theme']} - Day {d}",
                    "activities": activities
                })
                
            return {"days": fallback_days}
                    
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"System Error: {str(e)}")

@app.get("/api/geocode/{place}")
async def geocode_place(place: str, destination: str):
    cache_key = f"{place.lower()}_{destination.lower()}"
    if cache_key in GEO_CACHE:
        return {"coordinates": GEO_CACHE[cache_key]}

    token = os.getenv("MAPBOX_ACCESS_TOKEN")
    if not token:
        return {"coordinates": None}
        
    async with httpx.AsyncClient() as client:
        dest_cache_key = f"dest_{destination.lower()}"
        proximity_param = ""
        bbox_param = ""
        
        # 1. Get Destination Coordinates
        if dest_cache_key not in GEO_CACHE:
            try:
                dest_url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{destination}.json?access_token={token}&limit=1"
                dest_res = await client.get(dest_url, timeout=5.0)
                dest_data = dest_res.json()
                if dest_data.get('features') and len(dest_data['features']) > 0:
                    GEO_CACHE[dest_cache_key] = dest_data['features'][0]['center']
            except Exception:
                pass
                
        # 2. Attach Proximity Bias AND Strict Bounding Box
        if dest_cache_key in GEO_CACHE:
            lon, lat = GEO_CACHE[dest_cache_key]
            proximity_param = f"&proximity={lon},{lat}"
            
            # 🚨 THE FIX: Create a strict bounding box +/- 1.0 degree (~111km radius)
            # This absolutely traps the pins locally and prevents them from flying across India!
            bbox_param = f"&bbox={lon-1.0},{lat-1.0},{lon+1.0},{lat+1.0}"

        # 3. Search for the specific place
        # Prevent redundant queries like "Pathankot, Pathankot" if the AI already included the city name
        clean_place = place if destination.lower() in place.lower() else f"{place}, {destination}"
        
        url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{clean_place}.json?access_token={token}&limit=1&autocomplete=false{proximity_param}{bbox_param}"
        
        try:
            res = await client.get(url, timeout=5.0)
            data = res.json()
            
            if data.get('features') and len(data['features']) > 0:
                feature = data['features'][0]
                
                # Prevent "Airport/City Center" snapping!
                place_types = feature.get("place_type", [])
                if "place" in place_types or "district" in place_types or "region" in place_types or "country" in place_types:
                     return {"coordinates": None}
                     
                coords = feature['center']
                GEO_CACHE[cache_key] = coords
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