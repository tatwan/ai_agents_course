from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import dotenv_values
from google.adk.agents import Agent
from google.adk.integrations.openai import OpenAIResponsesLlm

# The model name comes from models.env at the repository folder
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "models.env").exists())
MODEL = dotenv_values(ROOT / "models.env")["MODEL_DEFAULT"]
llm = OpenAIResponsesLlm(model=MODEL)


def find_city(city: str) -> dict | None:
    """Look a city up in Open-Meteo: its name, country, coordinates and time zone."""
    geo = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1},
        timeout=10,
    )
    locations = geo.json().get("results", [])
    return locations[0] if locations else None


def get_weather(city: str) -> dict:
    """Get the current weather in a city."""
    location = find_city(city)
    if not location:
        return {"status": "error", "message": f"City not found: {city}"}
    weather = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": "temperature_2m,apparent_temperature,precipitation,wind_speed_10m",
        },
        timeout=10,
    )
    return {"status": "success", "city": location["name"], **weather.json()["current"]}


def get_local_time(city: str) -> dict:
    """Get the current local time in a city."""
    location = find_city(city)
    if not location:
        return {"status": "error", "message": f"City not found: {city}"}
    now = datetime.now(ZoneInfo(location["timezone"]))
    return {"status": "success", "city": location["name"], "day": now.strftime("%A"), "time": now.strftime("%H:%M")}


weather_specialist = Agent(
    name="weather_specialist",
    model=llm,
    description="Answers questions about current weather and local time in any city.",
    instruction=(
        "You are a weather and time specialist. Always use get_weather and get_local_time "
        "for live facts. Never guess. Keep answers short."
    ),
    tools=[get_weather, get_local_time],
)

activity_planner = Agent(
    name="activity_planner",
    model=llm,
    output_key="last_plan",
    description="Suggests fun activities, sights, and short afternoon plans for a city.",
    instruction=(
        "You are a friendly trip planner. Suggest two or three concrete, fun things to do "
        "in the city the user asks about. Keep it concise."
    ),
)

root_agent = Agent(
    name="trip_team",
    model=llm,
    description="Routes travel questions to the weather/time specialist or the activity planner.",
    instruction=(
        "You are the front desk of a travel helper team. "
        "Transfer to weather_specialist for live weather or local time questions. "
        "Transfer to activity_planner for things to do, itineraries, or trip ideas. "
        "Do not answer specialist questions yourself."
    ),
    sub_agents=[weather_specialist, activity_planner],
)
