import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

APP_NAME = "Warren"
HISTORY_PATH = Path(__file__).with_name(".warren_ai_history.sqlite3")
DEFAULT_WEBHOOK = ""  # set WEBHOOK_URL in .streamlit/secrets.toml (local) or the Streamlit Cloud Secrets box
PLACEHOLDER = "Message Warren"
EXAMPLES = (
    "What was JPMorgan’s net income in 3Q26?",
    "Compare net interest income across 1Q26, 2Q26, and 3Q26.",
    "Summarize the latest earnings call.",
    "How did investment banking fees change from 2Q26 to 3Q26?",
)

STYLES = """
<style>
:root {
    --paper: #1F1E1D;
    --rail: #262624;
    --ink: #ECECEC;
    --accent: #D97757;
    --muted: #b2aaa2;
    --edge: #494540;
}
[data-testid="stApp"], [data-testid="stMain"], [data-testid="stBottom"] > div {
    background: var(--paper);
    color: var(--ink);
}
[data-testid="stHeader"] { visibility: hidden; background: transparent; }
[data-testid="stExpandSidebarButton"] { visibility: visible; }
#MainMenu, footer { display: none; }
[data-testid="stSidebar"], [data-testid="stSidebarContent"] { background: var(--rail); }
[data-testid="stSidebar"] { border-right: 1px solid #393834; }
[data-testid="stSidebarUserContent"] { padding: 1.25rem 1rem 2rem; }
[data-testid="stMainBlockContainer"], [data-testid="stBottomBlockContainer"] {
    max-width: 49rem;
    padding-inline: clamp(1rem, 4vw, 2rem);
}
[data-testid="stMainBlockContainer"] { padding-top: 2.8rem; }
.warren-brand {
    display: flex;
    align-items: center;
    gap: .65rem;
    color: var(--ink);
    font: 500 1.65rem/1.2 Georgia, serif;
    margin-bottom: .8rem;
}
.warren-mark, [data-testid="stChatMessageAvatarAssistant"] {
    display: inline-grid;
    place-items: center;
    width: 1.8rem;
    height: 1.8rem;
    border: 1px solid var(--accent);
    border-radius: .45rem;
    color: var(--accent);
    background: transparent;
    font: 600 1.15rem/1 Georgia, serif;
}
[data-testid="stChatMessageAvatarAssistant"] > * { display: none; }
[data-testid="stChatMessageAvatarAssistant"]::after { content: "W"; }
.warren-section {
    margin: 1.1rem .35rem .15rem;
    color: var(--muted);
    font: 600 .8rem/1.3 system-ui, sans-serif;
}
.st-key-new_chat button, .st-key-chat_history button, .st-key-examples button {
    justify-content: flex-start;
    text-align: left;
    border-radius: .6rem;
    color: var(--ink);
}
.st-key-new_chat button { background: #32302d; border: 1px solid var(--edge); }
.st-key-new_chat button:hover { border-color: var(--accent); }
.st-key-chat_history button, .st-key-examples button {
    padding: .4rem .55rem;
    background: transparent;
    border: 1px solid transparent;
}
.st-key-chat_history button[kind="primary"], .st-key-chat_history button:hover,
.st-key-examples button:hover { background: #383531; color: var(--ink); }
.st-key-chat_history button[kind="primary"] { border-left-color: var(--accent); }
.st-key-chat_history button p, .st-key-examples button p { font-size: .89rem; }
.warren-hero { padding-top: clamp(3rem, 27vh, 16rem); text-align: center; }
.warren-hero p { color: var(--muted); margin: 0 0 1rem; font-size: 1rem; }
.warren-hero h1 {
    color: var(--ink);
    font: 400 clamp(2.7rem, 6vw, 4.35rem)/1.12 Georgia, serif;
    letter-spacing: -.045em;
    margin: 0 0 1.1rem;
    padding: 0;
}
[data-testid="stChatInput"] {
    background: #302e2c;
    border: 1px solid var(--edge);
    border-radius: 1.1rem;
}
[data-testid="stChatInput"]:focus-within { border-color: var(--accent); }
[data-testid="stChatInput"] textarea { color: var(--ink); }
[data-testid="stChatInput"] textarea::placeholder { color: var(--muted); }
[data-testid="stChatInputSubmitButton"]:enabled { background: var(--accent); color: #201c1a; }
[data-testid="stChatMessage"] {
    background: transparent;
    color: var(--ink);
    padding: .65rem 0;
}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
    width: fit-content;
    max-width: min(85%, 38rem);
    margin-left: auto;
    padding: .65rem 1rem;
    border-radius: 1.1rem 1.1rem .3rem 1.1rem;
    background: #353330;
    overflow-wrap: anywhere;
}
[data-testid="stChatMessageAvatarUser"] { display: none; }
[data-testid="stChatMessageContent"] { min-width: 0; overflow-x: auto; }
[data-testid="stChatMessageContent"] table {
    border-collapse: collapse;
    margin-block: .65rem;
    font-variant-numeric: tabular-nums;
}
[data-testid="stChatMessageContent"] :is(th, td) {
    border: 1px solid var(--edge);
    padding: .5rem .75rem;
}
[data-testid="stChatMessageContent"] th { background: #34312e; color: var(--ink); }
[data-testid="stChatMessageContent"] tr:nth-child(even) td { background: #272624; }
@media (max-width: 640px) {
    .warren-hero { padding-top: 16vh; }
}
</style>
"""


@contextmanager
def open_history():
    with closing(sqlite3.connect(HISTORY_PATH)) as db, db:
        yield db


def initialize_history():
    with open_history() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                updated_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY,
                chat_id TEXT NOT NULL REFERENCES chats(id),
                role TEXT NOT NULL,
                content TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS messages_by_chat ON messages(chat_id, id);
        """)


def select_chat(chat_id=None):
    st.session_state.chat_id = chat_id or str(uuid.uuid4())
    st.session_state.pop("pending_prompt", None)


def queue_prompt(prompt):
    st.session_state.pending_prompt = prompt


def queue_input(key):
    queue_prompt(st.session_state[key])


def save_question(chat_id, question):
    title = " ".join(question.split())
    if len(title) > 46:
        title = title[:45].rstrip() + "…"

    with open_history() as db:
        db.execute(
            """
            INSERT INTO chats (id, title, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at
            """,
            (chat_id, title, time.time_ns()),
        )
        db.execute(
            "INSERT INTO messages (chat_id, role, content) VALUES (?, 'user', ?)",
            (chat_id, question),
        )


def ask_warren(question, chat_id):
    try:
        webhook_url = st.secrets.get("WEBHOOK_URL", DEFAULT_WEBHOOK)
    except StreamlitSecretNotFoundError:
        webhook_url = DEFAULT_WEBHOOK

    if not webhook_url:
        return "Warren isn’t configured yet (missing WEBHOOK_URL secret)."

    try:
        response = requests.post(
            webhook_url,
            json={"question": question, "sessionId": chat_id},
            timeout=120,
        )
        response.raise_for_status()
        response_data = response.json()
    except (requests.RequestException, ValueError):
        return "I couldn’t reach Warren right now. Try sending your question again."

    answer = response_data.get("answer") if isinstance(response_data, dict) else None
    return answer if isinstance(answer, str) and answer.strip() else "I didn’t get an answer back. Try asking again."


st.set_page_config(page_title=APP_NAME, layout="centered", initial_sidebar_state="auto")
st.html(STYLES)
initialize_history()

if "chat_id" not in st.session_state:
    select_chat()
chat_id = st.session_state.chat_id
prompt = st.session_state.pop("pending_prompt", "").strip()
if prompt:
    save_question(chat_id, prompt)
    st.session_state.setdefault("my_chats", set()).add(chat_id)

with open_history() as db:
    mine = list(st.session_state.get("my_chats", ()))  # Recents are private to each visitor
    chats = db.execute(
        f"SELECT id, title FROM chats WHERE id IN ({','.join('?' * len(mine))}) ORDER BY updated_at DESC",
        mine,
    ).fetchall()
    messages = db.execute(
        "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id",
        (chat_id,),
    ).fetchall()

with st.sidebar:
    st.html("""
        <div class="warren-brand"><span class="warren-mark" aria-hidden="true">W</span>Warren</div>
    """)
    st.button("New chat", key="new_chat", icon=":material/add:", width="stretch", on_click=select_chat)
    st.html('<p class="warren-section">Recents</p>')
    if chats:
        with st.container(key="chat_history", gap=None):
            for saved_id, title in chats:
                st.button(
                    title,
                    key=f"history_{saved_id}",
                    type="primary" if saved_id == chat_id else "tertiary",
                    width="stretch",
                    on_click=select_chat,
                    args=(saved_id,),
                )

    st.html('<p class="warren-section">Example questions</p>')
    with st.container(key="examples", gap=None):
        for question in EXAMPLES:
            st.button(question, type="tertiary", width="stretch", on_click=queue_prompt, args=(question,))

if messages:
    for role, content in messages:
        with st.chat_message(role):
            st.markdown(content)

    st.chat_input(
        PLACEHOLDER,
        key="conversation_input",
        disabled=bool(prompt),
        on_submit=queue_input,
        args=("conversation_input",),
    )
else:
    st.html("""
        <div class="warren-hero">
            <h1>Hi, welcome.</h1>
            <p>Ask Warren about JPMorgan’s earnings, one quarter at a time.</p>
        </div>
    """)
    with st.container(key="welcome_composer"):
        st.chat_input(PLACEHOLDER, key="welcome_input", on_submit=queue_input, args=("welcome_input",))

if prompt:
    with st.chat_message("assistant"):
        with st.spinner("Searching the earnings reports…"):
            answer = ask_warren(prompt, chat_id)

    with open_history() as db:
        db.execute(
            "INSERT INTO messages (chat_id, role, content) VALUES (?, 'assistant', ?)",
            (chat_id, answer),
        )
    st.rerun()
