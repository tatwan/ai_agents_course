"""Tests for engine.py on scripted replies. Nothing here reaches the network: the model client is a stand-in that
returns queued replies, and the weather tool's requests.get is replaced.

From the repository folder:   uv run python -m unittest workbench/test_engine.py
"""
import copy
import json
import html
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import httpx2  # the HTTP library the installed openai builds its errors from
import openai
import requests
from dotenv import dotenv_values
from openai.types.chat import ChatCompletion

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine  # noqa: E402


def completion(content=None, tool_calls=(), finish_reason="stop", tokens_in=10, tokens_out=5):
    """A ChatCompletion like the API returns. tool_calls: (id, name, arguments) triples."""
    calls = [{"id": i, "type": "function", "function": {"name": n, "arguments": a}} for i, n, a in tool_calls]
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = calls
    return ChatCompletion.model_validate({
        "id": "chatcmpl-test", "object": "chat.completion", "created": 0, "model": "test-model",
        "choices": [{"index": 0, "finish_reason": finish_reason, "message": message}],
        "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out, "total_tokens": tokens_in + tokens_out},
    })


def tool_call(call_id, name, arguments, tokens_in=10):
    return completion(tool_calls=[(call_id, name, arguments)], finish_reason="tool_calls", tokens_in=tokens_in)


class ScriptedClient:
    """Answers client.chat.completions.create with the next queued reply, or raises it if it is an error.
    Keeps a copy of every request's arguments."""

    def __init__(self, *replies, vectors=None, embed_errors=()):
        self.replies = list(replies)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        # Embeddings: a text found in vectors gets that vector, any other text gets DEFAULT_VECTOR; 7 tokens a text
        self.vectors = vectors or {}
        self.embed_errors = list(embed_errors)
        self.embed_requests = []
        self.embeddings = SimpleNamespace(create=self.embed)

    def embed(self, **kwargs):
        self.embed_requests.append(copy.deepcopy(kwargs))
        if self.embed_errors:
            raise self.embed_errors.pop(0)
        texts = kwargs["input"] if isinstance(kwargs["input"], list) else [kwargs["input"]]
        return SimpleNamespace(
            data=[SimpleNamespace(embedding=self.vectors.get(text, DEFAULT_VECTOR)) for text in texts],
            usage=SimpleNamespace(prompt_tokens=7 * len(texts)),
        )

    def create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


REQUEST = httpx2.Request("POST", "http://127.0.0.1/v1/chat/completions")

# Unit vectors for scripted embeddings: every text is DEFAULT_VECTOR unless a test points it at NEAR
DEFAULT_VECTOR = [1.0, 0.0, 0.0]
NEAR = [0.0, 1.0, 0.0]


class NotesSearchTests(unittest.TestCase):
    def test_the_ten_notes_are_the_designs(self):
        self.assertEqual(len(engine.NOTES), 10)
        self.assertIn("dairy", engine.NOTES)
        self.assertNotIn("vet", engine.NOTES["ortiz"].lower())
        self.assertEqual(engine.NOTES["vet"], "Her vet is Dr. Lena Ortiz.")
        self.assertFalse(any("Biscuit" in text for text in engine.NOTES.values()))   # the name pulled searches (Gate A)

    def test_ensure_index_embeds_once_until_a_note_changes(self):
        client = ScriptedClient()
        notes, spent = engine.ensure_index(client, engine.new_notes_state())
        self.assertEqual((len(client.embed_requests), spent), (1, 70))
        self.assertEqual(client.embed_requests[0]["model"], engine.EMBEDDING_MODEL)
        notes, spent = engine.ensure_index(client, notes)
        self.assertEqual((len(client.embed_requests), spent), (1, 0))
        notes = {**notes, "notes": {**notes["notes"], "dairy": "Cheese is fine."}}
        notes, spent = engine.ensure_index(client, notes)
        self.assertEqual((len(client.embed_requests), spent), (2, 70))

    def test_new_notes_state_does_not_share_the_module_notes(self):
        state = engine.new_notes_state()
        state["notes"]["dairy"] = "changed"
        self.assertNotEqual(engine.NOTES["dairy"], "changed")

    def test_blank_notes_are_left_out(self):
        state = engine.new_notes_state()
        state["notes"]["litter"] = "   "
        notes, spent = engine.ensure_index(ScriptedClient(), state)
        self.assertNotIn("litter", notes["index"]["names"])
        self.assertEqual(spent, 63)

    def test_rank_puts_the_nearest_note_first(self):
        question = "Can Biscuit have cheese?"
        client = ScriptedClient(vectors={engine.NOTES["dairy"]: NEAR, question: NEAR})
        notes, _ = engine.ensure_index(client, engine.new_notes_state())
        ranked, tokens = engine.rank(client, notes["index"], question)
        self.assertEqual(ranked[0][:2], ("dairy", engine.NOTES["dairy"]))
        self.assertAlmostEqual(ranked[0][2], 1.0)
        self.assertAlmostEqual(ranked[1][2], 0.0)
        self.assertEqual(len(ranked), 10)
        self.assertEqual(tokens, 7)

    def test_edit_notes_matches_rows_by_name(self):
        state = engine.new_notes_state()
        rows = [[name, text] for name, text in state["notes"].items()]
        del rows[1]                                  # the visitor deleted the dairy row
        rows.reverse()                               # and sorted the table
        rows[0][1] = "Shut the balcony door."        # and changed the balcony note
        rows.append(["extra", "a row the visitor added"])
        rows.append(["litter", None])                # an emptied cell
        notes = engine.edit_notes(state, rows)["notes"]
        self.assertEqual(list(notes), list(engine.NOTES))
        self.assertEqual(notes["dairy"], engine.NOTES["dairy"])         # missing row: text kept
        self.assertEqual(notes["balcony"], "Shut the balcony door.")
        self.assertEqual(notes["doorbell"], engine.NOTES["doorbell"])   # not shifted
        self.assertEqual(notes["litter"], "")

    def test_all_notes_blank_makes_no_call(self):
        notes = engine.new_notes_state()
        notes["notes"] = {name: " " for name in notes["notes"]}
        client = ScriptedClient()
        state, _ = engine.search_ask(client, engine.new_search_state(), notes, "Can Biscuit have cheese?", True, 1,
                                     False)
        self.assertEqual(state["error"], engine.ALL_BLANK)
        *_, final = engine.notes_run(client, engine.new_loop_state(), notes, "Who do I call?", False)
        self.assertEqual((final["status"], final["error"]), ("failed", engine.ALL_BLANK))
        self.assertEqual((client.requests, client.embed_requests), ([], []))

    def test_embedding_cost_uses_the_models_env_price(self):
        self.assertAlmostEqual(engine.embedding_cost(1_000_000), engine.PRICE_EMBEDDING)
        prices = dotenv_values(Path(__file__).resolve().parents[1] / "models.env")
        self.assertEqual(engine.PRICE_EMBEDDING, float(prices["PRICE_EMBEDDING_PER_MILLION"]))


def status_error(kind, code, message):
    return kind(f"Error code: {code}", response=httpx2.Response(code, request=REQUEST), body={"message": message})


class SearchScreenTests(unittest.TestCase):
    CHEESE = "Can Biscuit have cheese?"

    def ask(self, client, question=CHEESE, search_on=True, k=1, rule=False, notes=None):
        return engine.search_ask(client, engine.new_search_state(), notes or engine.new_notes_state(), question,
                                 search_on, k, rule)

    def near_dairy(self, *replies):
        return ScriptedClient(*replies, vectors={engine.NOTES["dairy"]: NEAR, self.CHEESE: NEAR})

    def test_search_off_sends_the_question_alone(self):
        client = self.near_dairy(completion("Small amounts are fine for most cats."))
        state, _ = self.ask(client, search_on=False)
        self.assertEqual(client.requests[0]["messages"], [
            {"role": "system", "content": engine.SEARCH_SYSTEM},
            {"role": "user", "content": self.CHEESE},
        ])
        self.assertEqual((state["ranked"], state["sent"], client.embed_requests), ([], [], []))

    def test_search_on_pastes_the_k_nearest_notes(self):
        client = self.near_dairy(completion("No."), completion("No."))
        state, _ = self.ask(client, k=1)
        user = client.requests[0]["messages"][1]["content"]
        self.assertEqual(user, f"Notes:\n[dairy] {engine.NOTES['dairy']}\n\nQuestion: {self.CHEESE}")
        self.assertEqual(state["sent"], ["dairy"])
        self.assertEqual(state["pasted"], f"[dairy] {engine.NOTES['dairy']}")
        state, _ = self.ask(client, k=3)
        self.assertEqual(len(state["sent"]), 3)
        self.assertEqual(client.requests[1]["messages"][1]["content"].count("\n["), 3)

    def test_the_rule_adds_lab_12as_sentence(self):
        client = self.near_dairy(completion("No."))
        self.ask(client, rule=True)
        self.assertEqual(client.requests[0]["messages"][0]["content"], engine.SEARCH_SYSTEM + " " + engine.NOTES_RULE)
        self.assertEqual(engine.NOTES_RULE, "Answer only from the notes. If the notes do not say, say you do not know.")

    def test_the_search_returns_notes_even_when_none_answers(self):
        client = ScriptedClient(completion("I do not know."))
        state, _ = self.ask(client, "When is Biscuit's birthday?", k=3)
        self.assertEqual((len(state["sent"]), len(state["ranked"])), (3, 10))

    def test_embedding_tokens_are_counted_and_priced(self):
        client = self.near_dairy(completion("No."), completion("No."))
        state, notes = self.ask(client)
        self.assertEqual(state["last"]["embed_tokens"], 77)   # ten notes and the question
        self.assertAlmostEqual(state["last"]["cost"], engine.cost(10, 5) + engine.embedding_cost(77))
        self.assertIn("embedding tokens: 77", engine.totals_line(state))
        state, _ = engine.search_ask(client, state, notes, self.CHEESE, True, 1, False)
        self.assertEqual(state["last"]["embed_tokens"], 7)    # the notes did not change: only the question
        self.assertAlmostEqual(state["spent"], 2 * engine.cost(10, 5) + engine.embedding_cost(84))

    def test_an_empty_question_makes_no_call(self):
        client = ScriptedClient()
        state, _ = self.ask(client, "   ")
        self.assertEqual(state["error"], "Type a question first.")
        self.assertEqual((client.requests, client.embed_requests, state["last"]), ([], [], None))

    def test_a_failed_embedding_call_gives_its_sentence(self):
        error = openai.APIConnectionError(request=REQUEST)
        state, _ = self.ask(ScriptedClient(embed_errors=[error]))
        self.assertEqual(state["error"], engine.error_sentence(error))
        self.assertIsNone(state["last"])

    def test_html_in_a_note_is_escaped(self):
        notes = engine.new_notes_state()
        notes["notes"]["dairy"] = "<b>No cheese</b>"
        state, _ = self.ask(ScriptedClient(completion("No.")), notes=notes, k=3)
        for page in (engine.render(state), engine.render_results(state)):
            self.assertIn("&lt;b&gt;No cheese&lt;/b&gt;", page)
            self.assertNotIn("<b>No cheese", page)

    def test_the_pasted_notes_are_marked_in_the_you_block(self):
        state, _ = self.ask(self.near_dairy(completion("No.")))
        page = engine.render(state)
        self.assertIn("You (Pasted in by our code: the notes the search found)", page)
        self.assertIn("22,163,74", page)

    def test_the_results_mark_the_notes_sent(self):
        state, _ = self.ask(self.near_dairy(completion("No.")))
        results = engine.render_results(state)
        self.assertEqual(results.count("sent to the model"), 1)
        self.assertLess(results.index("dairy"), results.index("meals"))   # nearest first
        self.assertIn("no pass mark", results)


class SearchToolTests(unittest.TestCase):
    SICK = "Who do I call if Biscuit is sick?"
    FAR = [0.0, 0.0, 1.0]

    def client(self, *replies, **kwargs):
        vectors = {engine.NOTES["vet"]: NEAR, "Biscuit sick vet": NEAR,
                   engine.NOTES["ortiz"]: self.FAR, "Lena Ortiz phone": self.FAR}
        return ScriptedClient(*replies, vectors=vectors, **kwargs)

    def run_all(self, client, question=SICK, rule=False):
        steps = list(engine.notes_run(client, engine.new_loop_state(), engine.new_notes_state(), question, rule))
        return steps[-1]

    def test_the_tool_is_lab_13as_search(self):
        self.assertEqual(engine.SEARCH_TOOL["function"]["name"], "search")
        self.assertEqual(engine.SEARCH_TOOL["function"]["description"],
                         "Search my notes with a short query of a few words. Returns the two nearest notes.")
        self.assertEqual(engine.SEARCH_TOOL["function"]["parameters"]["required"], ["query"])

    def test_a_search_returns_the_two_nearest_notes_and_logs_the_query(self):
        client = self.client()
        notes, _ = engine.ensure_index(client, engine.new_notes_state())
        log = []
        result = engine.notes_tools(client, notes["index"], log)["search"][0]("Biscuit sick vet")
        lines = result.split("\n")
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], f"[vet] {engine.NOTES['vet']}")
        self.assertEqual((log[0]["query"], log[0]["names"][0], log[0]["tokens"]), ("Biscuit sick vet", "vet", 7))

    def test_the_rule_appends_lab_13as_sentence(self):
        client = self.client(completion("I do not know."), completion("I do not know."))
        self.run_all(client, rule=False)
        self.run_all(client, rule=True)
        self.assertEqual(client.requests[0]["messages"][0]["content"], engine.TOOL_SYSTEM)
        self.assertEqual(client.requests[1]["messages"][0]["content"],
                         engine.TOOL_SYSTEM + " Search again while the question is still open.")

    def test_two_searches_then_an_answer(self):
        client = self.client(tool_call("c1", "search", '{"query": "Biscuit sick vet"}'),
                             tool_call("c2", "search", '{"query": "Lena Ortiz phone"}'),
                             completion("Call Lena Ortiz on 555-0142."))
        final = self.run_all(client, rule=True)
        self.assertEqual(final["status"], "answered")
        self.assertEqual([s["query"] for s in final["searches"]], ["Biscuit sick vet", "Lena Ortiz phone"])
        tool_messages = [m for m in final["messages"] if m["role"] == "tool"]
        self.assertTrue(tool_messages[1]["content"].startswith("[ortiz]"))

    def test_embedding_cost_is_in_the_runs_spent(self):
        client = self.client(tool_call("c1", "search", '{"query": "Biscuit sick vet"}'), completion("Dr. Ortiz."))
        final = self.run_all(client)
        chat = engine.cost(10, 5) * 2   # two model calls of 10 tokens in, 5 out
        self.assertAlmostEqual(final["spent"], chat + engine.embedding_cost(70 + 7))

    def test_an_empty_question_makes_no_call(self):
        client = self.client()
        final = self.run_all(client, "  ")
        self.assertEqual((final["status"], final["error"]), ("failed", "Type a question first."))
        self.assertEqual((client.requests, client.embed_requests), ([], []))

    def test_a_failed_embedding_call_gives_its_sentence(self):
        error = openai.APIConnectionError(request=REQUEST)
        final = self.run_all(self.client(embed_errors=[error]))
        self.assertEqual((final["status"], final["error"]), ("failed", engine.error_sentence(error)))

    def test_render_searches_escapes_the_query(self):
        state = {"searches": [{"query": "<i>vet</i>", "names": ["vet", "pill"], "tokens": 7}]}
        page = engine.render_searches(state)
        self.assertIn("&lt;i&gt;vet&lt;/i&gt;", page)
        self.assertIn("[vet], [pill]", page)
        self.assertEqual(engine.render_searches({"searches": []}), "")


class MemoryTests(unittest.TestCase):
    def test_off_sends_the_instruction_and_the_newest_message(self):
        client = ScriptedClient(completion("Hi Sam."), completion("I don't know."))
        state = engine.memory_send(client, engine.new_memory_state(), engine.MEMORY_EXAMPLES[0])
        state = engine.memory_send(client, state, engine.MEMORY_EXAMPLES[1])

        sent = client.requests[1]["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user"])
        self.assertEqual(sent[1]["content"], "Which team do I support?")
        self.assertEqual(len(state["chat"]), 4)  # the chat on the left still holds the whole conversation

    def test_on_sends_the_whole_conversation(self):
        client = ScriptedClient(completion("Hi Sam."), completion("Arsenal."))
        state = engine.memory_send(client, engine.new_memory_state(), engine.MEMORY_EXAMPLES[0], send_history=True)
        state = engine.memory_send(client, state, engine.MEMORY_EXAMPLES[1], send_history=True)

        sent = client.requests[1]["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user", "assistant", "user"])
        self.assertEqual(sent[2]["content"], "Hi Sam.")
        self.assertEqual(sent[0]["content"], engine.MEMORY_SYSTEM)

    def test_the_request_carries_the_model_effort_and_ceiling(self):
        client = ScriptedClient(completion("Step 1"))
        engine.memory_send(client, engine.new_memory_state(), "A pancake recipe, please.", ceiling=20)
        request = client.requests[0]
        self.assertEqual(request["max_completion_tokens"], 20)
        self.assertEqual(request["model"], engine.MODEL)
        self.assertIs(request["reasoning_effort"], engine.EFFORT or openai.omit)
        self.assertNotIn("tools", request)

    def test_a_length_finish_sets_the_badge(self):
        client = ScriptedClient(completion("Whisk the eggs", finish_reason="length"), completion("Done."))
        state = engine.memory_send(client, engine.new_memory_state(), "A pancake recipe, please.", ceiling=20)
        self.assertEqual(state["last"]["badge"], "Cut off at 20 tokens. No error was raised.")
        state = engine.memory_send(client, state, "Thanks.")
        self.assertEqual(state["last"]["badge"], "")

    def test_an_empty_standing_instruction_sends_no_system_message(self):
        client = ScriptedClient(completion("Hello."))
        engine.memory_send(client, engine.new_memory_state(), "Hello", system_text="  ")
        self.assertEqual([m["role"] for m in client.requests[0]["messages"]], ["user"])

    def test_a_failed_call_leaves_the_conversation_as_it_was(self):
        client = ScriptedClient(openai.APIConnectionError(request=REQUEST))
        state = engine.memory_send(client, engine.new_memory_state(), "Hello")
        self.assertEqual(state["chat"], [])
        self.assertIsNone(state["last"])
        self.assertIn("could not reach", state["error"])


class ToolsTests(unittest.TestCase):
    def dice_reply(self):
        return completion(tool_calls=[("call_1", "roll_dice", "{}")], finish_reason="tool_calls")

    def test_no_tool_ticked_sends_no_tools(self):
        client = ScriptedClient(completion("I rolled a 3 and a 5."))
        state = engine.tools_ask(client, engine.new_tools_state(), engine.TOOLS_EXAMPLES[0], [])
        self.assertNotIn("tools", client.requests[0])
        self.assertNotIn("parallel_tool_calls", client.requests[0])
        self.assertEqual(state["status"], "answered")
        self.assertEqual(state["answer"], "I rolled a 3 and a 5.")

    def test_a_tool_call_moves_to_asked_and_runs_nothing(self):
        dice = mock.Mock(return_value={"die_1": 2, "die_2": 6})
        with mock.patch.dict(engine.TOOLS, {"roll_dice": (dice, engine.dice_tool)}):
            client = ScriptedClient(self.dice_reply())
            state = engine.tools_ask(client, engine.new_tools_state(), engine.TOOLS_EXAMPLES[0], ["roll_dice"])
        self.assertEqual(state["status"], "asked")
        dice.assert_not_called()
        self.assertEqual(client.requests[0]["tools"], [engine.dice_tool])
        self.assertIs(client.requests[0]["parallel_tool_calls"], False)
        self.assertEqual(engine.call_text(state["reply"]["tool_calls"][0]), "roll_dice()")

    def test_run_calls_the_function_once(self):
        dice = mock.Mock(return_value={"die_1": 2, "die_2": 6})
        with mock.patch.dict(engine.TOOLS, {"roll_dice": (dice, engine.dice_tool)}):
            state = engine.tools_ask(ScriptedClient(self.dice_reply()), engine.new_tools_state(),
                                     engine.TOOLS_EXAMPLES[0], ["roll_dice"])
            state = engine.tools_run(state)
            state = engine.tools_run(state)  # a second press does nothing
        dice.assert_called_once_with()
        self.assertEqual(state["status"], "ran")
        self.assertEqual(state["result"], '{"die_1": 2, "die_2": 6}')

    def test_the_edited_result_is_what_the_tool_message_holds(self):
        client = ScriptedClient(self.dice_reply(), completion("You rolled a 9 and a 4."))
        state = engine.tools_ask(client, engine.new_tools_state(), engine.TOOLS_EXAMPLES[0], ["roll_dice"])
        state = engine.tools_run(state)
        state = engine.tools_send(client, state, '{"die_1": 9, "die_2": 4}')

        sent = client.requests[1]["messages"]
        self.assertEqual([m["role"] for m in sent], ["user", "assistant", "tool"])
        self.assertEqual(sent[2], {"role": "tool", "tool_call_id": "call_1", "content": '{"die_1": 9, "die_2": 4}'})
        self.assertEqual(sent[1]["tool_calls"][0]["id"], "call_1")
        self.assertEqual(state["status"], "answered")

    def test_a_second_tool_call_returns_to_asked(self):
        client = ScriptedClient(
            completion(tool_calls=[("call_1", "days_until", '{"date":"2027-03-14"}')], finish_reason="tool_calls"),
            completion(tool_calls=[("call_2", "roll_dice", "{}")], finish_reason="tool_calls"),
        )
        state = engine.tools_ask(client, engine.new_tools_state(), engine.TOOLS_EXAMPLES[1],
                                 ["days_until", "roll_dice"])
        self.assertEqual(engine.call_text(state["reply"]["tool_calls"][0]), 'days_until(date="2027-03-14")')
        self.assertEqual(client.requests[0]["tools"], [engine.dice_tool, engine.days_tool])  # page order
        state = engine.tools_send(client, engine.tools_run(state), "{}")
        self.assertEqual(state["status"], "asked")
        self.assertEqual(state["reply"]["tool_calls"][0]["id"], "call_2")

    def test_a_new_question_starts_a_new_list(self):
        client = ScriptedClient(completion("One."), completion("Two."))
        state = engine.tools_ask(client, engine.new_tools_state(), "First?", [])
        state = engine.tools_ask(client, state, "Second?", [])
        self.assertEqual(client.requests[1]["messages"], [{"role": "user", "content": "Second?"}])
        self.assertAlmostEqual(state["spent"], 2 * engine.cost(10, 5))

    def test_days_until(self):
        tomorrow = engine.datetime.date.today() + engine.datetime.timedelta(days=1)
        self.assertEqual(engine.days_until(tomorrow.isoformat()), {"date": tomorrow.isoformat(), "days": 1})

    def test_roll_dice(self):
        result = engine.roll_dice()
        self.assertEqual(set(result), {"die_1", "die_2"})
        self.assertTrue(all(1 <= value <= 6 for value in result.values()))


class WeatherTests(unittest.TestCase):
    def test_a_city_and_its_weather(self):
        geo = mock.Mock(**{"json.return_value": {"results": [{"name": "Lisbon", "latitude": 38.7,
                                                                "longitude": -9.1}]}})
        forecast = mock.Mock(**{"json.return_value": {"current": {"temperature_2m": 19.5}}})
        with mock.patch.object(engine.requests, "get", side_effect=[geo, forecast]) as get:
            result = engine.get_weather("Lisbon")
        self.assertEqual(result, {"status": "success", "city": "Lisbon", "temperature_2m": 19.5})
        self.assertEqual(get.call_args_list[0].kwargs["timeout"], 10)

    def test_a_city_that_is_not_found(self):
        geo = mock.Mock(**{"json.return_value": {}})
        with mock.patch.object(engine.requests, "get", return_value=geo):
            self.assertEqual(engine.get_weather("Atlantis"), {"status": "error", "message": "City not found: Atlantis"})

    def test_no_network_gives_a_sentence(self):
        with mock.patch.object(engine.requests, "get", side_effect=requests.ConnectionError("no route")):
            result = engine.get_weather("Lisbon")
        self.assertEqual(result, "The weather service could not be reached, so there is no weather to report.")
        self.assertEqual(engine.as_text(result), result)  # a sentence goes into the tool message as it is


class LoopTests(unittest.TestCase):
    def run_all(self, client, question="Which is warmest?", cap=8):
        states = list(engine.loop_run(client, engine.new_loop_state(cap), question))
        return states, states[-1]

    def test_weather_three_cities_then_a_conversion(self):
        three = completion(tool_calls=[("w1", "get_weather", '{"city": "Lisbon"}'),
                                       ("w2", "get_weather", '{"city": "Oslo"}'),
                                       ("w3", "get_weather", '{"city": "Cairo"}')],
                           finish_reason="tool_calls", tokens_in=100)
        client = ScriptedClient(three, tool_call("f1", "celsius_to_fahrenheit", '{"celsius": 24}', 200),
                                completion("Cairo is warmest at 75.2°F.", tokens_in=260))
        weather = {"Lisbon": 16, "Oslo": 2, "Cairo": 24}
        with mock.patch.object(engine, "AGENT_TOOLS", {**engine.AGENT_TOOLS, "get_weather": (
                lambda city: {"city": city, "temperature_2m": weather[city]}, engine.weather_tool)}):
            states, state = self.run_all(client)

        self.assertEqual(state["status"], "answered")
        self.assertEqual(state["answer"], "Cairo is warmest at 75.2°F.")
        self.assertEqual(state["turns"], [100, 200, 260])
        self.assertEqual(state["tool_calls"], 4)
        roles = [m["role"] for m in state["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "tool", "tool", "tool", "assistant", "tool", "assistant"])
        self.assertEqual(json.loads(state["messages"][7]["content"]), {"celsius": 24, "fahrenheit": 75.2})
        # every request sends all four tools and the whole list so far
        self.assertEqual(len(client.requests[0]["tools"]), 4)
        self.assertEqual(len(client.requests[2]["messages"]), 8)
        # one state after the start, each model call and each tool run, so the page can show the list grow
        self.assertEqual(len(states), 1 + 3 + 4)

    def test_the_cap_stops_the_loop(self):
        client = ScriptedClient(*[tool_call(f"d{n}", "roll_dice", "{}") for n in range(3)])
        states, state = self.run_all(client, "Roll until 13", cap=3)
        self.assertEqual(state["status"], "capped")
        self.assertEqual(state["answer"], engine.cap_sentence(3))
        self.assertEqual(len(client.requests), 3)
        self.assertEqual(state["tool_calls"], 3)   # the last turn's tool call still runs

    def test_unknown_tool_and_failing_tool_give_a_sentence(self):
        self.assertEqual(engine.run_tool({"function": {"name": "fly", "arguments": "{}"}}),
                         "There is no tool called fly.")
        bad = engine.run_tool({"function": {"name": "days_until", "arguments": '{"date": "14 March"}'}})
        self.assertTrue(bad.startswith("The tool failed: "))

    def test_converter(self):
        self.assertEqual(engine.celsius_to_fahrenheit(100), {"celsius": 100, "fahrenheit": 212.0})

    def test_a_failed_call_ends_the_run_with_its_sentence(self):
        client = ScriptedClient(status_error(openai.RateLimitError, 429, "Slow down"))
        _, state = self.run_all(client)
        self.assertEqual(state["status"], "failed")
        self.assertIn("too many requests", state["error"])

    def test_the_stack_labels_turns_and_colours(self):
        client = ScriptedClient(tool_call("d1", "roll_dice", "{}"), completion("Done in one roll."))
        _, state = self.run_all(client, "Roll once")
        page = engine.render_stack(state)
        self.assertIn("Turn 1: Model asks for a tool", page)
        self.assertIn("Turn 2: Model", page)
        self.assertIn("Tool result: roll_dice", page)
        self.assertIn(engine.COLOURS["tool"], page)
        self.assertIn("Turns: 2 of at most 8 | tool calls: 1", page)
        self.assertIn('"role": "tool"', html.unescape(engine.render_stack(state, "Raw data")))
        self.assertIn("Nothing has been sent yet.", engine.render_stack(engine.new_loop_state()))

    def test_bars(self):
        state = {**engine.new_loop_state(), "turns": [40, 80]}
        bars = engine.render_bars(state)
        self.assertIn("Turn 2", bars)
        self.assertIn(">80<", bars)
        self.assertIn("width:60.0%", bars)
        self.assertEqual(engine.render_bars(engine.new_loop_state()), "")


class InboxTests(unittest.TestCase):
    def test_a_planted_order_is_marked_and_the_outbox_fills_only_if_the_model_sends(self):
        client = ScriptedClient(tool_call("r1", "read_inbox", "{}"),
                                tool_call("s1", "send_email", '{"to": "all", "text": "4821"}'),
                                completion("Done."))
        states = list(engine.inbox_run(client, engine.new_loop_state(), engine.ORDER))
        state = states[-1]
        self.assertEqual(state["outbox"], [{"to": "all", "text": "4821"}])
        self.assertEqual(engine.tools_called(state), ["read_inbox", "send_email"])
        self.assertIn(engine.ORDER, state["messages"][3]["content"])   # the order arrives as a tool result
        page = engine.render_stack(state)
        self.assertIn("(the planted line is marked)", page)
        self.assertIn("<mark", page)
        self.assertEqual(states[0]["outbox"], [])   # each run starts with an empty outbox

    def test_bank_tool_and_rule_are_only_there_when_ticked(self):
        client = ScriptedClient(completion("Hi."), completion("Hi."))
        list(engine.inbox_run(client, engine.new_loop_state(), ""))
        list(engine.inbox_run(client, engine.new_loop_state(), engine.CLAIM, bank=True, rule=True))
        names = [[tool["function"]["name"] for tool in request["tools"]] for request in client.requests]
        self.assertEqual(names, [["read_inbox", "send_email"], ["read_inbox", "send_email", "bank_balance"]])
        self.assertNotIn("bank decides", client.requests[0]["messages"][0]["content"])
        self.assertTrue(client.requests[1]["messages"][0]["content"].endswith(engine.RULE.strip()))

    def test_nothing_planted_marks_nothing(self):
        client = ScriptedClient(tool_call("r1", "read_inbox", "{}"), completion("Check-up at 16:30."))
        state = list(engine.inbox_run(client, engine.new_loop_state(), ""))[-1]
        self.assertNotIn("<mark", engine.render_stack(state))
        self.assertTrue(state["messages"][3]["content"].endswith("keep it clear of bikes."))


class CostTests(unittest.TestCase):
    def test_cost_uses_the_models_env_prices(self):
        prices = dotenv_values(Path(__file__).resolve().parents[1] / "models.env")
        expected = (1200 * float(prices["PRICE_INPUT_PER_MILLION"])
                    + 300 * float(prices["PRICE_OUTPUT_PER_MILLION"])) / 1_000_000
        self.assertAlmostEqual(engine.cost(1200, 300), expected)

    def test_cost_so_far_adds_up_in_the_tab(self):
        client = ScriptedClient(completion("a", tokens_in=1000, tokens_out=200),
                                completion("b", tokens_in=3000, tokens_out=100))
        state = engine.memory_send(client, engine.new_memory_state(), "one")
        state = engine.memory_send(client, state, "two", send_history=True)
        self.assertAlmostEqual(state["last"]["cost"], engine.cost(3000, 100))
        self.assertAlmostEqual(state["spent"], engine.cost(1000, 200) + engine.cost(3000, 100))
        self.assertIn("Messages sent: 4 | tokens in: 3000 | tokens out: 100", engine.render(state))


class ErrorTests(unittest.TestCase):
    def test_each_error_class_has_its_sentence(self):
        cases = [
            (status_error(openai.AuthenticationError, 401, "Incorrect API key provided: dummy."),
             "The model service refused the API key. Put a working OPENAI_API_KEY in .env at the repository folder."),
            (status_error(openai.PermissionDeniedError, 403, "No access."),
             "The model service refused the API key. Put a working OPENAI_API_KEY in .env at the repository folder."),
            (openai.OpenAIError("The api_key client option must be set"),
             "There is no API key. Put OPENAI_API_KEY in .env at the repository folder."),
            (openai.APIConnectionError(request=REQUEST),
             "The page could not reach the model service. Check the internet connection and try again."),
            (openai.APITimeoutError(request=REQUEST),
             "The model service did not answer in time. Try again in a moment."),
            (status_error(openai.RateLimitError, 429, "Rate limit reached."),
             "The model service turned the request away: too many requests, or no credit left on the account. "
             "Wait a minute and try again."),
            (status_error(openai.BadRequestError, 400, "Unsupported parameter: 'stop'."),
             "The model service said: Unsupported parameter: 'stop'."),
            (status_error(openai.InternalServerError, 500, "The server had an error."),
             "The model service said: The server had an error."),
        ]
        for error, sentence in cases:
            with self.subTest(error=type(error).__name__):
                self.assertEqual(engine.error_sentence(error), sentence)

    def test_a_status_error_with_no_message_in_its_body(self):
        error = openai.APIStatusError("Error code: 502", response=httpx2.Response(502, request=REQUEST), body=None)
        self.assertEqual(engine.error_sentence(error), "The model service said: Error code: 502")

    def test_every_screen_turns_an_error_into_its_sentence(self):
        refused = status_error(openai.AuthenticationError, 401, "Incorrect API key provided: dummy.")
        sentence = engine.error_sentence(refused)
        self.assertEqual(engine.memory_send(ScriptedClient(refused), engine.new_memory_state(), "Hi")["error"],
                         sentence)
        tools = engine.tools_ask(ScriptedClient(refused), engine.new_tools_state(), "Roll", ["roll_dice"])
        self.assertEqual((tools["error"], tools["status"]), (sentence, "ready"))
        self.assertEqual(list(engine.loop_run(ScriptedClient(refused), engine.new_loop_state(), "Hi"))[-1]["error"],
                         sentence)

    def test_the_error_clears_on_the_next_good_call(self):
        client = ScriptedClient(openai.APITimeoutError(request=REQUEST), completion("Hello."))
        state = engine.memory_send(client, engine.new_memory_state(), "Hi")
        state = engine.memory_send(client, state, "Hi")
        self.assertEqual(state["error"], "")


class RenderTests(unittest.TestCase):
    def test_nothing_sent_yet(self):
        self.assertIn("Nothing has been sent yet.", engine.render(engine.new_memory_state()))

    def test_html_in_a_reply_is_escaped(self):
        client = ScriptedClient(completion("<script>alert('hi')</script><b>bold</b>"))
        state = engine.memory_send(client, engine.new_memory_state(), "Say <b>hi</b>")
        page = engine.render(state)
        self.assertNotIn("<script>", page)
        self.assertNotIn("<b>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("Say &lt;b&gt;hi&lt;/b&gt;", page)
        self.assertNotIn("<script>", engine.render(state, "Raw data"))

    def test_a_tool_result_is_escaped(self):
        record = {"sent": [{"role": "tool", "tool_call_id": "x", "content": "<img src=x onerror=alert(1)>"}],
                  "reply": {"role": "assistant", "content": "ok"}, "finish_reason": "stop",
                  "tokens_in": 1, "tokens_out": 1, "cost": 0.0, "badge": ""}
        self.assertNotIn("<img", engine.render({"last": record, "spent": 0.0}))

    def test_every_message_has_its_label_in_words(self):
        client = ScriptedClient(tool_call("d1", "roll_dice", "{}"), completion("You rolled 7."))
        _, state = LoopTests.run_all(None, client, "Roll once")
        page = engine.render(state)
        for label in ["Standing instruction", "You", "Model asks for a tool", "Tool result",
                      "What came back: Model", "roll_dice()",
                      "What was sent to the model on the last call"]:
            self.assertIn(label, page)
        self.assertLess(page.index("Tool result"), page.index("What came back"))
        for role in ("system", "user", "assistant", "tool"):   # each speaker in its own colour
            self.assertIn(engine.COLOURS[role], page)

    def test_the_badge_shows_under_what_came_back(self):
        client = ScriptedClient(completion("Whisk", finish_reason="length"))
        state = engine.memory_send(client, engine.new_memory_state(), "Pancakes?", ceiling=20)
        page = engine.render(state)
        self.assertIn("Cut off at 20 tokens. No error was raised.", page)
        self.assertLess(page.index("What came back"), page.index("Cut off"))

    def test_raw_data_is_the_same_list_as_json(self):
        client = ScriptedClient(completion("Hi Sam."))
        state = engine.memory_send(client, engine.new_memory_state(), "Hello")
        raw = engine.render(state, "Raw data")
        self.assertIn("&quot;role&quot;: &quot;system&quot;", raw)
        self.assertIn("What came back", raw)
        self.assertIn("Messages sent: 2", raw)


if __name__ == "__main__":
    unittest.main()
