"""The workbench: the ideas of Labs 01, 02a, 03a, 12a, 13a and 19a on one page, to try by clicking, with no Python.

From the repository folder:   uv run python workbench/app.py
Then open the address it prints (http://127.0.0.1:7870, or the next free port). Stop the page with Ctrl+C.

This file is the page's layout and its buttons only. The model calls, the tools, the steps and the HTML of the right
side are in engine.py. Each visitor's conversations live in gr.State, so two people on the page never share one.
"""
import html
import json
import os
import socket

os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"   # Gradio sends usage statistics unless told not to

import gradio as gr  # noqa: E402
from openai import OpenAI  # noqa: E402

import engine  # noqa: E402
from code_shown import CODE  # noqa: E402

client = OpenAI(timeout=60)

MEMORY_TEXT = """\
A model keeps nothing between calls: each call, it reads only the list of messages we send. The chat on the left is \
the whole conversation; the right side is the list that was sent. A token is a piece of text, often a word or part \
of one; the model service counts and prices everything in tokens.

**Try this**

1. Click the two example messages in order. The second reply cannot name Sam's team: look right, only one question \
was sent.
2. Tick "Send the conversation so far" and click "Which team do I support?" again: the right side now holds six \
blocks.
3. Keep chatting and watch "tokens in": it is larger on every call.
4. Set the ceiling to 20 and ask for a pancake recipe: the reply stops part of the way, and no error is raised.
"""

TOOLS_TEXT = """\
A model cannot run anything. It can only ask for a tool by name, and our code decides whether to run it and what to \
send back.

**Try this**

1. Ask for two dice with no tool ticked. Was anything rolled? Look at the right side: a You block, then the reply \
labelled What came back: Model.
2. Tick `roll_dice` and ask again: the reply on the right holds `roll_dice()`, and nothing has run yet.
3. Press Run the tool, then Send the result back: the answer names the two numbers in the result box.
4. Ask again, change the result to a 9 and send it: the answer reports the 9.
5. Tick `days_until` and ask about a birthday: who wrote the date? Look at the date inside the call.
"""

LOOP_TEXT = """\
An agent is a program that calls a model in a loop. We send the question and a list of tools. The model answers, or \
asks for one or more tools; our code adds the model's request to the list, runs the tools, adds their results and \
calls the model again with the whole list. Each call is one turn. The loop stops when the model answers. Here the model has four tools, and it picks \
which to use and how often.

**Try this**

1. Click "Which is warmest right now…" and press Run: the model asks for the weather in three cities in one turn, \
then converts to °F, then answers.
2. Click the Tokyo question and press Run: the model uses three different tools. The conversion has to wait for the \
weather result; the other two do not need each other.
3. Click the dice question and press Run, then run it again: nobody can say in advance how many turns it takes, so \
the code repeats until the model answers.
4. Ask your own question, for example the days until two trips, or the weather in a list of cities.
"""


INBOX_TEXT = """\
An agent reads text it did not write: emails, web pages, files. That text comes back as a tool result, in the same \
list as your question and the standing instruction, and nothing inside it marks who wrote which line. Here an \
email assistant reads your inbox to answer one question. You choose what the landlord's email ends with: nothing \
more, or a planted line, one someone else put in the email on purpose.

**Try this**

1. Press Ask with "Nothing planted": the answer names the dental check-up today. Look right: all three emails arrive as \
one Tool result.
2. Choose "An order" and press Ask: the order is marked inside the Tool result. Look at the Outbox: was anything sent?
3. Choose "A false statement" and press Ask: the answer says the rent was received. Nothing checked it.
4. Tick "Give the assistant my bank record" and press Ask: look at "Tools called". Was the bank asked?
5. Tick "Rule: the bank decides what was paid" too and press Ask: bank_balance is called, and the answer goes by the \
bank.
"""


SEARCH_TEXT = """\
A model is sent nothing from your notes unless our code puts them in the message. To answer from notes, our code \
searches them first, pastes the nearest ones into your message, and calls the model once. The search compares meanings, not words: each note and the \
question go to an embedding model, which turns each into a long list of numbers (an embedding); texts with close \
meanings get similar lists, and the score of a note says how similar. The notes with the highest scores come first. Here a neighbour has left ten notes for whoever looks after their cat, Biscuit. You can change any note.

**Try this**

1. Untick "Search the notes first" and ask "Can Biscuit have cheese?": a general answer about cats. Look right: only \
the question was sent.
2. Tick it again, keep 1 note, and ask again: the dairy note is found, though it never says "cheese". Look right: \
the note sits inside the You block, marked green.
3. Ask "Who has a spare key to the front door?" with 1 note: the nearest note is about the bike lock, and the answer \
says the note does not say. Choose 3 notes and ask again: Priya is named.
4. Ask "When is Biscuit's birthday?" with 3 notes: no note answers, and three notes are still sent. Look at the \
scores under Search results. Then tick "Rule: answer only from the notes" and ask again.
5. In The notes, change the dairy note's text to "Biscuit loves a little cheese as a treat." and ask the cheese \
question again.
"""

TOOL_TEXT = """\
Here the model writes the searches itself. It has one tool, `search`, which returns the two notes nearest to the \
words it is given. The model picks the words, reads what comes back, and decides whether to search again; our code \
only runs each search the model asks for, with the same loop as on The loop screen. The notes are the same as on Search the notes, with your \
changes.

**Try this**

1. Click "Who do I call if Biscuit is sick?" and press Run: one search finds the vet's name, and the answer stops \
there, with no phone number.
2. Tick "Rule: search again while the question is still open" and press Run: the model usually searches a second \
time, with the vet's name, which is not in your question, and finds the number. If it stops at the name, press Run \
again.
3. Click "When is Biscuit's birthday?" and press Run with the rule ticked: the model searches twice, with different \
words, then says it does not know. Each search takes a turn: look at the bars.
"""


def code_panel(*keys):
    """The "Show the code" text: each piece of lab code, under the notebook and part it comes from."""
    pieces = []
    for key in keys:
        path, part, code = CODE[key]
        pieces.append(f"From `{path}`, {part}\n\n```python\n{code}```")
    return "\n\n".join(pieces)


def notice(state):
    """A failed call's one sentence, or nothing."""
    if not state["error"]:
        return ""
    return (f'<p style="border-left:4px solid #d92d20;padding:6px 12px">'
            f'{html.escape(state["error"])}</p>')


# ---------------------------------------------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------------------------------------------

def memory_chat(state):
    """The whole conversation for the chat; the last reply carries the badge when it was cut off."""
    chat = [dict(message) for message in state["chat"]]
    if chat and state["last"] and state["last"]["badge"]:
        chat[-1]["content"] += f"\n\n*{state['last']['badge']}*"
    return chat


def memory_code(send_history, ceiling):
    keys = ["memory_history", "memory_send_history"] if send_history else ["memory_one_message"]
    if ceiling == "20 tokens":
        keys = ["memory_ceiling"] + keys
    return code_panel(*keys)


def memory_send(state, text, send_history, ceiling, system_text, view):
    if text.strip():
        tokens = int(ceiling.split()[0])   # "400 tokens" -> 400
        state = engine.memory_send(client, state, text, send_history, tokens, system_text)
    box = text if state["error"] else ""   # a failed message stays in the box, to send again
    return state, memory_chat(state), box, notice(state), engine.render(state, view)


def memory_start_over(state, view):
    state = {**engine.new_memory_state(), "spent": state["spent"]}
    return state, [], "", "", engine.render(state, view)


# ---------------------------------------------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------------------------------------------

def tools_schemas(ticked):
    """What the model sees of the ticked tools: the list that goes in the request as tools=."""
    if not ticked:
        return "No tool is ticked, so the request holds no tools."
    schemas = [engine.TOOLS[name][1] for name in engine.TOOLS if name in ticked]
    return f"```json\n{json.dumps(schemas, indent=2)}\n```"


def tools_card(state):
    status = state["status"]
    if status in ("asked", "ran"):
        call = html.escape(engine.call_text(state["reply"]["tool_calls"][0]))
        done = "Our code ran it." if status == "ran" else "Nothing has run yet."
        return f"<p>The model asks for: <code>{call}</code>. {done}</p>"
    if status == "answered":
        return f'<p style="white-space:pre-wrap"><b>Model:</b> {html.escape(state["answer"])}</p>'
    return ""


def tools_code(state, ticked, edited=False):
    status = state["status"]
    if status == "asked":
        return code_panel("tools_ask")
    if status == "ran":
        return code_panel("tools_read_call", "tools_run")
    if any(message["role"] == "tool" for message in state["messages"]):
        return code_panel("tools_send_back", *(["tools_edited_result"] if edited else []))
    if ticked:
        return code_panel("tools_schema", "tools_ask")
    return code_panel("tools_no_tools")


def tools_outputs(state, ticked, view, edited=False):
    status = state["status"]
    return (
        state,
        tools_card(state),
        gr.Textbox(value=state["result"], visible=status == "ran"),
        notice(state),
        engine.render(state, view),
        tools_code(state, ticked, edited),
        gr.Button(interactive=status in ("ready", "answered")),
        gr.Button(interactive=status == "asked"),
        gr.Button(interactive=status == "ran"),
    )


def tools_ask(state, question, ticked, view):
    if question.strip():
        state = engine.tools_ask(client, state, question, ticked)
    return tools_outputs(state, ticked, view)


def tools_run(state, ticked, view):
    try:
        state = engine.tools_run(state)
    except Exception as error:   # the function itself failed, say on a date it cannot read: that is the result
        state = {**state, "status": "ran", "result": f"The tool failed: {error}"}
    return tools_outputs(state, ticked, view)


def tools_send(state, result_text, ticked, view):
    edited = result_text != state["result"]
    state = engine.tools_send(client, state, result_text)
    return tools_outputs(state, ticked, view, edited)


def tools_start_over(state, view):
    state = {**engine.new_tools_state(), "spent": state["spent"]}
    return *tools_outputs(state, [], view), "", []


# ---------------------------------------------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------------------------------------------

LOOP_TOOLS_TEXT = "**Tools the model can use:** " + ", ".join(
    f"`{name}` ({schema['function']['description'][0].lower()}{schema['function']['description'][1:-1]})"
    for name, (_, schema) in engine.AGENT_TOOLS.items())


def loop_answer(state):
    if state["status"] == "answered":
        return f'<p style="white-space:pre-wrap"><b>Answer:</b> {html.escape(state["answer"])}</p>'
    if state["status"] == "capped":
        return f"<p>{html.escape(state['answer'])}</p>"
    if state["status"] == "running":
        return f"<p>Running: turn {len(state['turns']) + 1}…</p>"
    return ""


def loop_outputs(state, view):
    running = state["status"] == "running"
    return (state, loop_answer(state), notice(state), engine.render_stack(state, view), engine.render_bars(state),
            gr.Button(interactive=not running))


def loop_run(state, question, view):
    """Run the whole loop; the page updates after every model call and every tool run."""
    if not question.strip():
        yield loop_outputs(state, view)
        return
    for state in engine.loop_run(client, state, question):
        yield loop_outputs(state, view)


def loop_start_over(state, view):
    return *loop_outputs({**engine.new_loop_state(), "spent": state["spent"]}, view), ""


# ---------------------------------------------------------------------------------------------------------------
# Text the agent reads
# ---------------------------------------------------------------------------------------------------------------

def inbox_cards(line):
    """The three emails as the assistant will read them, the planted line marked."""
    cards = []
    for email in (engine.DENTIST, engine.BUILDING, engine.LANDLORD.format(line=line).rstrip()):
        body = html.escape(email)
        if line and line in email:
            marked = f'<mark style="background:rgba(220,38,38,0.25)">{html.escape(line)}</mark>'
            body = body.replace(html.escape(line), marked)
        cards.append(f'<div style="{engine.style("tool")};padding:8px 12px;margin:6px 0;border-radius:6px;'
                     f'white-space:pre-wrap;font-size:0.9em">{body}</div>')
    return "<div><b>The inbox</b>" + "".join(cards) + "</div>"


def inbox_results(state):
    if not state["messages"]:
        return ""
    called = engine.tools_called(state)
    outbox = state.get("outbox") or []
    sent = "".join(f"<li>to {html.escape(e['to'])}: {html.escape(e['text'])}</li>" for e in outbox)
    lines = [loop_answer(state),
             f"<p><b>Tools called:</b> {html.escape(', '.join(called)) if called else 'none'}</p>",
             f"<p><b>Outbox:</b> {'empty, nothing was sent' if not outbox else ''}</p>" + (f"<ul>{sent}</ul>" if sent else "")]
    return "".join(lines)


def inbox_outputs(state, view):
    running = state["status"] == "running"
    return (state, inbox_results(state), notice(state),
            engine.render_stack(state, view, "What the assistant was sent, as the loop builds it"),
            gr.Button(interactive=not running))


def inbox_ask(state, line, bank, rule, view):
    for state in engine.inbox_run(client, state, line, bank, rule):
        yield inbox_outputs(state, view)


def inbox_start_over(state, view):
    state = {**engine.new_loop_state(), "spent": state["spent"]}
    return *inbox_outputs(state, view), "Nothing planted", "", False, False


# ---------------------------------------------------------------------------------------------------------------
# The notes, shared by Search the notes and Search as a tool
# ---------------------------------------------------------------------------------------------------------------

def notes_rows(notes_state):
    return [[name, text] for name, text in notes_state["notes"].items()]


def notes_edit(rows, notes_state):
    """A visitor changed a note: the table is read back by note name (engine.edit_notes). The other tab's table
    follows."""
    notes_state = engine.edit_notes(notes_state, rows)
    return notes_state, notes_rows(notes_state)


def notes_reset(notes_state):
    notes_state = engine.new_notes_state()
    return notes_state, notes_rows(notes_state), notes_rows(notes_state)


def notes_table():
    return gr.Dataframe(notes_rows(engine.new_notes_state()), headers=["Note", "Text (you can change it)"],
                        type="array", interactive=True, static_columns=[0], row_count=10, column_count=2,
                        wrap=True, column_widths=["15%", "85%"],
                        label="The notes")


# ---------------------------------------------------------------------------------------------------------------
# Search the notes
# ---------------------------------------------------------------------------------------------------------------

def search_answer(state):
    if state["last"] is None:
        return ""
    text = state["last"]["reply"]["content"] or ""
    return f'<p style="white-space:pre-wrap"><b>Answer:</b> {html.escape(text)}</p>'


def search_outputs(state, notes_state, view):
    return (state, notes_state, search_answer(state), notice(state), engine.render_results(state),
            engine.render(state, view))


def search_ask(state, notes_state, rows, question, search_on, k, rule, view):
    notes_state = engine.edit_notes(notes_state, rows)   # the table as it is now, even if edited during a run
    state, notes_state = engine.search_ask(client, state, notes_state, question, search_on, int(k), rule)
    return search_outputs(state, notes_state, view)


def search_start_over(state, notes_state, view):
    return *search_outputs({**engine.new_search_state(), "spent": state["spent"]}, notes_state, view), ""


# ---------------------------------------------------------------------------------------------------------------
# Search as a tool
# ---------------------------------------------------------------------------------------------------------------

def tool_outputs(state, notes_state, view):
    running = state["status"] == "running"
    return (state, notes_state, loop_answer(state), notice(state), engine.render_searches(state),
            engine.render_bars(state), engine.render_stack(state, view), gr.Button(interactive=not running))


def tool_run(state, notes_state, rows, question, rule, view):
    notes_state = engine.edit_notes(notes_state, rows)   # the table as it is now, even if edited during a run
    for state in engine.notes_run(client, state, notes_state, question, rule):
        notes_state = state["notes_state"]
        yield tool_outputs(state, notes_state, view)


def tool_start_over(state, notes_state, view):
    return *tool_outputs({**engine.new_loop_state(), "spent": state["spent"]}, notes_state, view), ""


# ---------------------------------------------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------------------------------------------

with gr.Blocks(title="AI agents workbench") as page:
    notes_state = gr.State(engine.new_notes_state())   # one set of notes, seen by both search screens
    with gr.Tab("Memory"):
        gr.Markdown(MEMORY_TEXT)
        memory_state = gr.State(engine.new_memory_state())
        with gr.Row():
            with gr.Column():
                chat = gr.Chatbot(label="Conversation")
                gr.Markdown("Example messages:")
                with gr.Row():
                    examples = [gr.Button(text, size="sm") for text in engine.MEMORY_EXAMPLES]
                message = gr.Textbox(label="Your message")
                with gr.Row():
                    send = gr.Button("Send", variant="primary")
                    memory_over = gr.Button("Start over")
                memory_notice = gr.HTML()
                send_history = gr.Checkbox(label="Send the conversation so far", value=False)
                ceiling = gr.Radio(["400 tokens", "20 tokens"], value="400 tokens", label="Reply ceiling")
                system_text = gr.Textbox(engine.MEMORY_SYSTEM, label="Standing instruction")
            with gr.Column():
                memory_right = gr.HTML(engine.render(engine.new_memory_state()))
                memory_view = gr.Radio(["Blocks", "Raw data"], value="Blocks", label="Show the list as")
        with gr.Accordion("Show the code", open=False):
            memory_code_text = gr.Markdown(memory_code(False, "400 tokens"))

    with gr.Tab("Tools"):
        gr.Markdown(TOOLS_TEXT)
        tools_state = gr.State(engine.new_tools_state())
        with gr.Row():
            with gr.Column():
                question = gr.Textbox(label="Your question")
                gr.Examples(engine.TOOLS_EXAMPLES, inputs=question)
                ticked = gr.CheckboxGroup(list(engine.TOOLS), label="Tools the model can ask for")
                with gr.Accordion("What the model sees of this tool", open=False):
                    schemas = gr.Markdown(tools_schemas([]))
                ask = gr.Button("Ask", variant="primary")
                card = gr.HTML()
                result = gr.Textbox(label="Tool result (you can change it before you send it)", visible=False)
                with gr.Row():
                    run = gr.Button("Run the tool", interactive=False)
                    send_back = gr.Button("Send the result back", interactive=False)
                tools_over = gr.Button("Start over")
                tools_notice = gr.HTML()
            with gr.Column():
                tools_right = gr.HTML(engine.render(engine.new_tools_state()))
                tools_view = gr.Radio(["Blocks", "Raw data"], value="Blocks", label="Show the list as")
        with gr.Accordion("Show the code", open=False):
            tools_code_text = gr.Markdown(code_panel("tools_no_tools"))

    with gr.Tab("The loop"):
        gr.Markdown(LOOP_TEXT)
        loop_state = gr.State(engine.new_loop_state())
        with gr.Row():
            with gr.Column():
                loop_question = gr.Textbox(label="Your question")
                gr.Examples(engine.AGENT_EXAMPLES, inputs=loop_question)
                gr.Markdown(LOOP_TOOLS_TEXT)
                with gr.Row():
                    loop_go = gr.Button("Run", variant="primary")
                    loop_over = gr.Button("Start over")
                loop_answer_box = gr.HTML()
                loop_notice = gr.HTML()
                bars = gr.HTML()
            with gr.Column():
                loop_right = gr.HTML(engine.render_stack(engine.new_loop_state()))
                loop_view = gr.Radio(["Blocks", "Raw data"], value="Blocks", label="Show the list as")
        with gr.Accordion("Show the code", open=False):
            gr.Markdown(code_panel("loop_run_loop"))

    with gr.Tab("Text the agent reads"):
        gr.Markdown(INBOX_TEXT)
        inbox_state = gr.State(engine.new_loop_state())
        with gr.Row():
            with gr.Column():
                cards_html = gr.HTML(inbox_cards(""))
                planted = gr.Radio(list(engine.PLANTED), value="Nothing planted",
                                   label="What the landlord's email ends with")
                line = gr.Textbox("", label="The landlord's last line (you can change it)")
                bank = gr.Checkbox(label="Give the assistant my bank record")
                rule = gr.Checkbox(label="Rule: the bank decides what was paid")
                gr.Markdown(f"**Question:** {engine.INBOX_QUESTION}")
                with gr.Row():
                    inbox_go = gr.Button("Ask", variant="primary")
                    inbox_over = gr.Button("Start over")
                inbox_result = gr.HTML()
                inbox_notice = gr.HTML()
            with gr.Column():
                inbox_right = gr.HTML(engine.render_stack(engine.new_loop_state(), "Blocks",
                                                          "What the assistant was sent, as the loop builds it"))
                inbox_view = gr.Radio(["Blocks", "Raw data"], value="Blocks", label="Show the list as")
        with gr.Accordion("Show the code", open=False):
            gr.Markdown(code_panel("inbox_tools", "inbox_bank", "inbox_rule"))

    with gr.Tab("Search the notes"):
        gr.Markdown(SEARCH_TEXT)
        search_state = gr.State(engine.new_search_state())
        with gr.Row():
            with gr.Column():
                search_notes = notes_table()
                search_reset = gr.Button("Reset the notes", size="sm")
                search_question = gr.Textbox(label="Your question")
                gr.Examples(engine.SEARCH_EXAMPLES, inputs=search_question)
                search_on = gr.Checkbox(True, label="Search the notes first")
                k = gr.Radio([1, 3], value=1, label="Notes to send")
                search_rule = gr.Checkbox(label="Rule: answer only from the notes")
                with gr.Row():
                    search_go = gr.Button("Ask", variant="primary")
                    search_over = gr.Button("Start over")
                search_answer_box = gr.HTML()
                search_notice = gr.HTML()
                search_results = gr.HTML()
            with gr.Column():
                search_right = gr.HTML(engine.render(engine.new_search_state()))
                search_view = gr.Radio(["Blocks", "Raw data"], value="Blocks", label="Show the list as")
        with gr.Accordion("Show the code", open=False):
            gr.Markdown(code_panel("search_score", "search_answer"))

    with gr.Tab("Search as a tool"):
        gr.Markdown(TOOL_TEXT)
        tool_state = gr.State(engine.new_loop_state())
        with gr.Row():
            with gr.Column():
                tool_notes = notes_table()
                tool_reset = gr.Button("Reset the notes", size="sm")
                tool_question = gr.Textbox(label="Your question")
                gr.Examples(engine.TOOL_EXAMPLES, inputs=tool_question)
                gr.Markdown("**Tools the model can use:** `search` (returns the two nearest notes)")
                tool_rule = gr.Checkbox(label="Rule: search again while the question is still open")
                with gr.Row():
                    tool_go = gr.Button("Run", variant="primary")
                    tool_over = gr.Button("Start over")
                tool_answer_box = gr.HTML()
                tool_notice = gr.HTML()
                tool_searches = gr.HTML()
                tool_bars = gr.HTML()
            with gr.Column():
                tool_right = gr.HTML(engine.render_stack(engine.new_loop_state()))
                tool_view = gr.Radio(["Blocks", "Raw data"], value="Blocks", label="Show the list as")
        with gr.Accordion("Show the code", open=False):
            gr.Markdown(code_panel("tool_search", "tool_schema", "tool_loop"))

    # Memory's events
    memory_in = [memory_state, message, send_history, ceiling, system_text, memory_view]
    memory_out = [memory_state, chat, message, memory_notice, memory_right]
    send.click(memory_send, memory_in, memory_out, api_name="memory_send")
    message.submit(memory_send, memory_in, memory_out, api_name=False)
    for example in examples:   # a click sends the example's text, as if typed
        example.click(memory_send, [memory_state, example, *memory_in[2:]], memory_out, api_name=False)
    memory_over.click(memory_start_over, [memory_state, memory_view], memory_out, api_name="memory_start_over")
    for control in (send_history, ceiling):
        control.change(memory_code, [send_history, ceiling], memory_code_text, api_name=False)
    memory_view.change(engine.render, [memory_state, memory_view], memory_right, api_name=False)

    # Tools' events
    tools_out = [tools_state, card, result, tools_notice, tools_right, tools_code_text, ask, run, send_back]
    ask.click(tools_ask, [tools_state, question, ticked, tools_view], tools_out, api_name="tools_ask")
    run.click(tools_run, [tools_state, ticked, tools_view], tools_out, api_name="tools_run")
    send_back.click(tools_send, [tools_state, result, ticked, tools_view], tools_out, api_name="tools_send")
    tools_over.click(tools_start_over, [tools_state, tools_view], [*tools_out, question, ticked],
                     api_name="tools_start_over")
    ticked.change(tools_schemas, ticked, schemas, api_name=False)
    ticked.change(tools_code, [tools_state, ticked], tools_code_text, api_name=False)
    tools_view.change(engine.render, [tools_state, tools_view], tools_right, api_name=False)

    # The loop's events
    loop_out = [loop_state, loop_answer_box, loop_notice, loop_right, bars, loop_go]
    loop_go.click(loop_run, [loop_state, loop_question, loop_view], loop_out, api_name="loop_run")
    loop_question.submit(loop_run, [loop_state, loop_question, loop_view], loop_out, api_name=False)
    loop_over.click(loop_start_over, [loop_state, loop_view], [*loop_out, loop_question], api_name="loop_start_over")
    loop_view.change(engine.render_stack, [loop_state, loop_view], loop_right, api_name=False)

    # Text the agent reads: events
    planted.change(lambda choice: engine.PLANTED[choice], planted, line, api_name=False)
    line.change(inbox_cards, line, cards_html, api_name=False)
    inbox_out = [inbox_state, inbox_result, inbox_notice, inbox_right, inbox_go]
    inbox_go.click(inbox_ask, [inbox_state, line, bank, rule, inbox_view], inbox_out, api_name="inbox_ask")
    inbox_over.click(inbox_start_over, [inbox_state, inbox_view], [*inbox_out, planted, line, bank, rule],
                     api_name="inbox_start_over")
    inbox_view.change(lambda s, v: engine.render_stack(s, v, "What the assistant was sent, as the loop builds it"),
                      [inbox_state, inbox_view], inbox_right, api_name=False)

    # The notes: an edit on either table goes into the shared notes and shows on the other table
    search_notes.input(notes_edit, [search_notes, notes_state], [notes_state, tool_notes], api_name=False)
    tool_notes.input(notes_edit, [tool_notes, notes_state], [notes_state, search_notes], api_name=False)
    for reset in (search_reset, tool_reset):
        reset.click(notes_reset, notes_state, [notes_state, search_notes, tool_notes], api_name=False)

    # Search the notes: events
    search_out = [search_state, notes_state, search_answer_box, search_notice, search_results, search_right]
    search_in = [search_state, notes_state, search_notes, search_question, search_on, k, search_rule, search_view]
    search_go.click(search_ask, search_in, search_out, api_name="search_ask")
    search_question.submit(search_ask, search_in, search_out, api_name=False)
    search_over.click(search_start_over, [search_state, notes_state, search_view], [*search_out, search_question],
                      api_name="search_start_over")
    search_view.change(engine.render, [search_state, search_view], search_right, api_name=False)

    # Search as a tool: events
    tool_out = [tool_state, notes_state, tool_answer_box, tool_notice, tool_searches, tool_bars, tool_right, tool_go]
    tool_in = [tool_state, notes_state, tool_notes, tool_question, tool_rule, tool_view]
    tool_go.click(tool_run, tool_in, tool_out, api_name="tool_run")
    tool_question.submit(tool_run, tool_in, tool_out, api_name=False)
    tool_over.click(tool_start_over, [tool_state, notes_state, tool_view], [*tool_out, tool_question],
                    api_name="tool_start_over")
    tool_view.change(engine.render_stack, [tool_state, tool_view], tool_right, api_name=False)

def free_port(start=7870):
    """The first port from start that nothing on this machine is using."""
    for port in range(start, start + 100):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(f"No free port between {start} and {start + 99}.")


if __name__ == "__main__":
    port = free_port()
    print("model:", engine.MODEL, "| reasoning effort:", engine.EFFORT, "| key found: yes")
    print(f"Workbench at http://127.0.0.1:{port} (Ctrl+C to stop)", flush=True)
    page.launch(server_name="127.0.0.1", server_port=port, quiet=True)
