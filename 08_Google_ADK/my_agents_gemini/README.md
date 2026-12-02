# Gemini demo agents for `adk web`

This folder holds the same three demo agents as `my_agent/`, configured to run natively on Google's Gemini API (`GEMINI_MODEL` from `models.env`, using `GEMINI_API_KEY` from `.env`).

## Run the web UI

From `08_Google_ADK/`:

```bash
uv run adk web my_agents_gemini
```

Open the URL it prints (usually `http://127.0.0.1:8000`) and pick an agent from the top-left menu:

1. **`city_buddy`** — Single agent with live tools + session state.
   - Ask: *"I'm in Lisbon and my friend is in Tokyo. What time is it for each of us, and what's the weather like?"* (shows 4 parallel tool calls in one event)
   - Follow up: *"Add an umbrella and sunscreen to my packing list."* (open the **State** tab to watch `packing_list` update live)
2. **`surprise_trip`** — 3-step `Workflow` (`START -> pick_city -> check_weather -> plan_agent -> END`).
   - Send: *"go"*
   - Inspect the graph on the left, the 3 sequential events on the right, and `city`, `weather`, and `plan` in the **State** tab.
3. **`trip_team`** — Multi-agent team (`sub_agents`).
   - Ask: *"What's the weather in Tokyo right now?"* (transfers to `weather_specialist`)
   - Follow up: *"Suggest a fun afternoon plan for Kyoto."* (transfers to `activity_planner`, saves `last_plan` in **State**)

Because this folder uses Gemini directly, ADK's Visual Agent Builder (`+ New Agent`) in `adk web` also works when `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) is set in `.env`.
