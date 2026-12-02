import random
from pathlib import Path

import requests
from dotenv import dotenv_values
from google.adk.agents import Agent
from google.adk.agents.context import Context
from google.adk.integrations.openai import OpenAIResponsesLlm
from google.adk.workflow import START, Workflow

# The model name comes from models.env at the repository folder
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "models.env").exists())
MODEL = dotenv_values(ROOT / "models.env")["MODEL_DEFAULT"]

CITIES = ["Cape Town", "Kyoto", "Lisbon", "Marrakesh", "Mexico City", "Reykjavik"]


def pick_city(ctx: Context) -> str:
    """Pick the destination at random and save it to session state."""
    city = random.choice(CITIES)
    ctx.state["city"] = city
    return city


def check_weather(city: str, ctx: Context) -> str:
    """Fetch today's live weather for the chosen city and save it to session state."""
    geo = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1},
        timeout=10,
    ).json().get("results", [])
    if not geo:
        report = f"{city}: weather unavailable"
    else:
        loc = geo[0]
        cur = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "current": "temperature_2m,precipitation,wind_speed_10m",
            },
            timeout=10,
        ).json()["current"]
        report = (
            f"{loc['name']}, {loc['country']}: {cur['temperature_2m']}°C, "
            f"precipitation {cur['precipitation']} mm, wind {cur['wind_speed_10m']} km/h"
        )
    ctx.state["weather"] = report
    return report


plan_agent = Agent(
    name="plan_agent",
    model=OpenAIResponsesLlm(model=MODEL),
    output_key="plan",
    instruction=(
        "You get a city and its live weather. Name the city and temperature, then suggest "
        "one fitting thing to do there on a free afternoon, in two short sentences."
    ),
)

root_agent = Workflow(
    name="surprise_trip",
    edges=[(START, pick_city, check_weather, plan_agent)],
)
