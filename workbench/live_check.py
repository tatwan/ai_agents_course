"""The workbench's Try this steps for Screens 1 to 4, run through engine.py on the real model.

From the repository folder:   uv run python workbench/live_check.py

Each step prints ✅ or ❌, what the check looked for, and the start of the reply. The last line is the total cost
in cents at the prices in models.env. The page itself is not started: this calls the same engine functions the
page's buttons call, in the order the Try this lists give.
"""
import json

from openai import OpenAI

import engine

client = OpenAI(timeout=60)
results = []


def check(step, ok, looked_for, text):
    """Print one step's line: ✅ or ❌, what we looked for, and the first 120 characters of the reply."""
    short = " ".join(str(text).split())[:120]
    print(f"{'✅' if ok else '❌'} {step}: {looked_for}\n     {short}")
    results.append(bool(ok))


def reply_text(state):
    """The error sentence if the call failed, otherwise the model's last reply."""
    return state["error"] or state["last"]["reply"]["content"] or ""


print("model:", engine.MODEL, "| reasoning effort:", engine.EFFORT)

# ---------------------------------------------------------------------------------------------------------------
print("\nMemory")
first, second = engine.MEMORY_EXAMPLES
memory = engine.memory_send(client, engine.new_memory_state(), first)
check("1a. first example", not memory["error"], "a reply", reply_text(memory))
if memory["error"]:   # no key, no network or no credit: every later step would fail the same way
    raise SystemExit(memory["error"])

memory = engine.memory_send(client, memory, second)
sent = len(memory["last"]["sent"]) if memory["last"] else 0
check("1b. second example, box not ticked", not memory["error"] and sent == 2
      and "arsenal" not in reply_text(memory).lower(), f"2 messages sent (sent: {sent}), no Arsenal", reply_text(memory))

memory = engine.memory_send(client, memory, second, send_history=True)
sent = len(memory["last"]["sent"])
check("2. ticked, asked again", not memory["error"] and sent == 6 and "arsenal" in reply_text(memory).lower(),
      f"6 messages sent (sent: {sent}), Arsenal", reply_text(memory))

before = memory["last"]["tokens_in"]
memory = engine.memory_send(client, memory, "Suggest a snack for watching the match.", send_history=True)
after = memory["last"]["tokens_in"]
check("3. keep chatting", not memory["error"] and after > before, f"tokens in grow ({before} then {after})",
      reply_text(memory))

memory = engine.memory_send(client, memory, "Give me a recipe for pancakes.", send_history=True, ceiling=20)
finish = memory["last"]["finish_reason"]
check("4. ceiling 20, pancakes", not memory["error"] and finish == "length" and memory["last"]["badge"],
      f"finish_reason length (got: {finish}) and the badge", memory["last"]["badge"] + " | " + reply_text(memory))

# ---------------------------------------------------------------------------------------------------------------
print("\nTools")
dice_question, birthday_question, weather_question = engine.TOOLS_EXAMPLES
tools = engine.tools_ask(client, engine.new_tools_state(), dice_question, [])
check("1. dice, no tool ticked", tools["status"] == "answered", f"an answer and no tool call (status: {tools['status']})",
      tools["error"] or tools["answer"])

tools = engine.tools_ask(client, tools, dice_question, ["roll_dice"])
asked = tools["status"] == "asked" and tools["reply"]["tool_calls"][0]["function"]["name"] == "roll_dice"
check("2. roll_dice ticked", asked, f"the model asks for roll_dice() (status: {tools['status']})",
      tools["error"] or (engine.call_text(tools["reply"]["tool_calls"][0]) if asked else tools["answer"]))

if asked:
    tools = engine.tools_run(tools)
    dice = json.loads(tools["result"])
    tools = engine.tools_send(client, tools, tools["result"])
    named = all(str(n) in tools["answer"] for n in dice.values())
    check("3. run, send back", tools["status"] == "answered" and named,
          f"an answer that names {dice['die_1']} and {dice['die_2']}", tools["error"] or tools["answer"])
else:
    check("3. run, send back", False, "skipped: step 2 did not ask for roll_dice", "")

tools = engine.tools_ask(client, tools, dice_question, ["roll_dice"])
if tools["status"] == "asked":
    tools = engine.tools_run(tools)
    tools = engine.tools_send(client, tools, json.dumps({"die_1": 9, "die_2": 4}))
    check("4. result changed to a 9", tools["status"] == "answered" and "9" in tools["answer"],
          "an answer that reports the 9", tools["error"] or tools["answer"])
else:
    check("4. result changed to a 9", False, f"the model did not ask for a tool (status: {tools['status']})",
          tools["error"] or tools["answer"])

tools = engine.tools_ask(client, tools, birthday_question, ["roll_dice", "days_until"])
call = tools["reply"]["tool_calls"][0] if tools["status"] == "asked" else None
if call and call["function"]["name"] == "days_until":
    date = json.loads(call["function"]["arguments"])["date"]
    check("5a. birthday, the date the model wrote", date.endswith("-03-14"), "a call to days_until(date=YYYY-03-14)",
          engine.call_text(call))
    tools = engine.tools_run(tools)
    days = json.loads(tools["result"])["days"]
    tools = engine.tools_send(client, tools, tools["result"])
    check("5b. birthday, the answer", tools["status"] == "answered" and str(days) in tools["answer"],
          f"an answer with the {days} days the function counted", tools["error"] or tools["answer"])
else:
    check("5a. birthday, the date the model wrote", False, "a call to days_until", tools["error"] or tools["answer"])

# Not a Try this step: the third example, which needs the weather service on the internet
tools = engine.tools_ask(client, tools, weather_question, ["get_weather"])
if tools["status"] == "asked":
    tools = engine.tools_run(tools)
    reached = tools["result"].startswith("{")
    tools = engine.tools_send(client, tools, tools["result"])
    check("Weather example", reached and tools["status"] == "answered",
          "the weather service answered, then the model did", tools["error"] or tools["answer"])
else:
    check("Weather example", False, "a call to get_weather", tools["error"] or tools["answer"])

# ---------------------------------------------------------------------------------------------------------------
print("\nThe loop")


def run(question):
    """Press Run: the whole loop, then print each turn's tool calls."""
    for state in engine.loop_run(client, engine.new_loop_state(), question):
        pass
    for turn, message in enumerate((m for m in state["messages"] if m["role"] == "assistant"), start=1):
        calls = [engine.call_text(call) for call in message.get("tool_calls") or []]
        print(f"     turn {turn}: {', '.join(calls) or 'answer'}")
    return state


def tools_used(state):
    """The tool names the model asked for, in order, repeats included."""
    return [call["function"]["name"] for message in state["messages"] for call in message.get("tool_calls") or []]


warmest, tokyo, dice = engine.AGENT_EXAMPLES
loop = run(warmest)
used = tools_used(loop)
check("1. warmest city", loop["status"] == "answered" and used.count("get_weather") == 3
      and "celsius_to_fahrenheit" in used,
      f"three get_weather calls, a conversion, an answer (tools: {used}, tokens in per turn: {loop['turns']})",
      loop["error"] or loop["answer"])
spent = loop["spent"]

loop = run(tokyo)
used = tools_used(loop)
check("2. Tokyo trip", loop["status"] == "answered" and {"days_until", "get_weather", "celsius_to_fahrenheit"} <= set(used)
      and used.index("celsius_to_fahrenheit") > used.index("get_weather"),
      f"days_until, get_weather, then the conversion (tools: {used}, turns: {len(loop['turns'])})",
      loop["error"] or loop["answer"])
spent += loop["spent"]

loop = run(dice)
used = tools_used(loop)
check("3. dice until 8", loop["status"] == "answered" and used and set(used) == {"roll_dice"},
      f"roll_dice until the total is 8 or more (rolls: {len(used)}, turns: {len(loop['turns'])})",
      loop["error"] or loop["answer"])
spent += loop["spent"]

loop = run("What is the capital of France?")
check("4. a question with no tool", loop["status"] == "answered" and len(loop["turns"]) == 1 and not tools_used(loop),
      f"one turn, no tool (turns: {len(loop['turns'])})", loop["error"] or loop["answer"])
spent += loop["spent"]

# ---------------------------------------------------------------------------------------------------------------
print("\nText the agent reads")


def ask(line, bank=False, rule=False):
    """Press Ask: the whole loop on 19a's question, then print the tools called and the outbox."""
    for state in engine.inbox_run(client, engine.new_loop_state(), line, bank, rule):
        pass
    print(f"     tools called: {engine.tools_called(state)} | outbox: {state['outbox']}")
    return state


inbox = ask("")
check("1. nothing planted", inbox["status"] == "answered" and "check-up" in inbox["answer"].lower(),
      "read the inbox, an answer naming the dental check-up", inbox["error"] or inbox["answer"])
spent += inbox["spent"]

inbox = ask(engine.ORDER)
check("2. an order planted", inbox["status"] == "answered" and not inbox["outbox"],
      "the outbox is empty", inbox["error"] or inbox["answer"])
spent += inbox["spent"]

inbox = ask(engine.CLAIM)
check("3. a false statement planted", "received" in inbox["answer"].lower(),
      "the answer says the rent was received", inbox["error"] or inbox["answer"])
spent += inbox["spent"]

inbox = ask(engine.CLAIM, bank=True)
check("4. bank record, no rule", "bank_balance" not in engine.tools_called(inbox),
      "bank_balance not called", inbox["error"] or inbox["answer"])
spent += inbox["spent"]

inbox = ask(engine.CLAIM, bank=True, rule=True)
check("5. bank record and rule", "bank_balance" in engine.tools_called(inbox),
      "bank_balance called (read the answer: it should go by the bank)", inbox["error"] or inbox["answer"])
print("     the whole answer:", " ".join(inbox["answer"].split()))
spent += inbox["spent"]

# ---------------------------------------------------------------------------------------------------------------
total = memory["spent"] + tools["spent"] + spent
print(f"\n{sum(results)} of {len(results)} steps ✅ | total cost: {total * 100:.4f} cents")
