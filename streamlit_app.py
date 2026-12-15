"""Web interface for the Secure RAG Chatbot.

    streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8501 \
        --browser.gatherUsageStats false

A client of the running API only: sign-in, permissions and guardrails are all
enforced by the API. You sign in once per browser session; the access token is
renewed automatically and is kept in server memory, never written to disk.
"""

import os

import httpx
import streamlit as st

API = os.getenv("RAG_API_URL", "http://127.0.0.1:8510/api/v1")

BLOCK_REASONS = {
    "PROMPT_INJECTION_PATTERN": "it looks like an attempt to override the assistant's rules.",
    "PII_DETECTED": "it contains personal data (email, phone or Aadhaar number).",
    "PII_IN_OUTPUT": "the answer contained personal data.",
    "NEMO_INPUT_BLOCKED": "the safety check rejected the question.",
    "NEMO_OUTPUT_BLOCKED": "the safety check rejected the answer.",
    "AZURE_CONTENT_FILTER": "Azure's content filter rejected it.",
    "GUARDRAIL_RATE_LIMITED": "the AI service is busy. Please retry in a minute.",
    "GUARDRAIL_UNAVAILABLE": "the safety check could not run. Please retry.",
}


class SessionExpired(Exception):
    pass


def send(method: str, path: str, token: str | None = None, **kwargs) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.request(method, API + path, headers=headers, timeout=300, **kwargs)


def call(method: str, path: str, **kwargs) -> httpx.Response:
    """Authorized request; renews an expired access token once."""
    response = send(method, path, st.session_state.access_token, **kwargs)
    if response.status_code != 401:
        return response
    renewed = send("POST", "/auth/refresh",
                   json={"refresh_token": st.session_state.refresh_token})
    if not renewed.is_success:
        raise SessionExpired
    store_tokens(renewed.json())
    return send(method, path, st.session_state.access_token, **kwargs)


def store_tokens(tokens: dict) -> None:
    st.session_state.access_token = tokens["access_token"]
    st.session_state.refresh_token = tokens["refresh_token"]


def problem(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if response.status_code == 500:
        return "The server hit an error (the AI service may be busy). Please retry shortly."
    return f"Error {response.status_code}: {detail or response.reason_phrase}"


def sign_out(message: str | None = None) -> None:
    st.session_state.clear()
    if message:
        st.session_state.notice = message
    st.rerun()


def login_page() -> None:
    st.title("Secure RAG Chatbot")
    if notice := st.session_state.pop("notice", None):
        st.warning(notice)
    with st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        response = send("POST", "/auth/login",
                        json={"username": username, "password": password})
        if response.is_success:
            store_tokens(response.json())
            st.session_state.username = username
            st.rerun()
        st.error(problem(response))


def show_message(message: dict) -> None:
    with st.chat_message(message["role"]):
        if message.get("blocked"):
            st.warning(message["text"])
        elif message["role"] == "assistant":
            # No images: text from a document must not make the browser call out.
            st.markdown(message["text"].replace("![", "["))
        else:
            st.text(message["text"])
        if message.get("pages"):
            st.caption("Source pages: " + ", ".join(map(str, message["pages"])))


def chat_page(top_k: int) -> None:
    st.header("Chat")
    messages = st.session_state.setdefault("messages", [])
    for message in messages:
        show_message(message)

    if not (question := st.chat_input("Ask about your documents")):
        return
    messages.append({"role": "user", "text": question})
    show_message(messages[-1])

    body = {"question": question, "top_k": top_k}
    if conversation_id := st.session_state.get("conversation_id"):
        body["conversation_id"] = conversation_id
    with st.spinner("Thinking..."):
        response = call("POST", "/ask", json=body)

    if not response.is_success:
        reply = {"role": "assistant", "text": problem(response), "blocked": True}
    else:
        result = response.json()
        if result["status"] == "blocked":
            reason = BLOCK_REASONS.get(result.get("reason"), result.get("reason"))
            reply = {"role": "assistant", "text": f"Blocked: {reason}", "blocked": True}
        else:
            st.session_state.conversation_id = result["conversation_id"]
            reply = {"role": "assistant", "text": result["answer"],
                     "pages": sorted({c["page_number"] for c in result["citations"]})}
    messages.append(reply)
    show_message(reply)


def documents_page() -> None:
    st.header("Documents")
    if notice := st.session_state.pop("done", None):
        st.success(notice)

    response = call("GET", "/documents")
    if not response.is_success:
        st.error(problem(response))
        return
    documents = response.json()["documents"]

    with st.expander("Upload a PDF"):
        file = st.file_uploader("PDF file", type="pdf")
        if file and st.button("Upload and index"):
            with st.spinner("Indexing..."):
                uploaded = call("POST", "/documents", files={
                    "file": (file.name, file.getvalue(), "application/pdf")})
            if uploaded.is_success:
                st.session_state.done = f"Indexed {uploaded.json()['chunks']} chunks."
                st.rerun()
            st.error(problem(uploaded))

    if not documents:
        st.info("No documents are available to you.")
        return
    names = {d["document_id"]: d["filename"] for d in documents}
    document_id = st.selectbox("Document", list(names), format_func=names.get)

    # Editors (update permission) also see deleted chunks; readers get a
    # read-only view. The API enforces both.
    listed = call("GET", f"/documents/{document_id}/chunks",
                  params={"detail": True, "include_deleted": True})
    editor = listed.status_code != 403
    if not editor:
        listed = call("GET", f"/documents/{document_id}/chunks",
                      params={"detail": True})
    chunks = listed.json()["chunks"] if listed.is_success else []
    show_deleted = editor and st.toggle("Show deleted chunks")
    if not show_deleted:
        chunks = [c for c in chunks if c["status"] == "active"]
    if not chunks:
        st.info("No readable chunks in this document.")
    else:
        if not editor:
            st.caption("Read-only: you do not have permission to edit this document.")
        pages = sorted({c["page_number"] for c in chunks})
        page = st.selectbox(f"Page ({len(chunks)} chunks in total)", pages)
        on_page = [c for c in chunks if c["page_number"] == page]
        for chunk in on_page:
            chunk_page(chunk, editor)
        st.divider()
        delete_button(f"Delete page {page}", f"/pages/{on_page[0]['page_id']}",
                      on_page[0]["page_id"])
    delete_button("Delete the whole document", f"/documents/{document_id}",
                  document_id)


def chunk_page(chunk: dict, editor: bool) -> None:
    """One chunk: edit, save, reindex, delete, or restore."""
    chunk_id = chunk["chunk_id"]
    if chunk["status"] == "deleted":
        st.text_area("Deleted chunk", chunk["text"], disabled=True,
                     key=f"text-{chunk_id}")
        if st.button("Restore this chunk", key=f"restore-{chunk_id}"):
            act("POST", f"/chunks/{chunk_id}/restore", "Chunk restored.")
        return
    text = st.text_area("Chunk" + (" (edited)" if chunk["edited"] else ""),
                        chunk["text"], key=f"text-{chunk_id}",
                        disabled=not editor, height=120)
    if not editor:
        return
    save, reindex, delete = st.columns(3)
    with save:
        if st.button("Save", key=f"save-{chunk_id}",
                     disabled=text.strip() == chunk["text"].strip()):
            act("PATCH", f"/chunks/{chunk_id}", "Chunk saved and re-embedded.",
                json={"text": text})
    with reindex:
        if st.button("Reindex", key=f"reindex-{chunk_id}"):
            act("POST", f"/chunks/{chunk_id}/reindex", "Chunk re-embedded.")
    with delete:
        delete_button("Delete", f"/chunks/{chunk_id}", chunk_id)


def act(method: str, path: str, message: str, **kwargs) -> None:
    response = call(method, path, **kwargs)
    if response.is_success:
        st.session_state.done = message
        st.rerun()
    st.error(problem(response))


def delete_button(label: str, path: str, key: str) -> None:
    """Deletion cannot be undone, so it needs a second click."""
    with st.popover(label):
        st.write("This cannot be undone.")
        if st.button("Yes, delete", key=f"delete-{key}"):
            response = call("DELETE", path)
            if response.is_success:
                st.session_state.done = "Deleted."
                st.rerun()
            st.error(problem(response))


def main() -> None:
    st.set_page_config(page_title="Secure RAG Chatbot", page_icon="🔒")
    try:
        if "access_token" not in st.session_state:
            login_page()
            return
        with st.sidebar:
            st.write("Signed in as")
            st.text(st.session_state.username)
            view = st.radio("View", ["Chat", "Documents"])
            top_k = st.slider("Passages used per answer", 1, 20, 8)
            if st.button("New conversation"):
                st.session_state.pop("messages", None)
                st.session_state.pop("conversation_id", None)
            if st.button("Sign out"):
                call("POST", "/auth/logout",
                     json={"refresh_token": st.session_state.refresh_token})
                sign_out()
        if view == "Chat":
            chat_page(top_k)
        else:
            documents_page()
    except SessionExpired:
        sign_out("Your session ended. Please sign in again.")
    except httpx.TransportError:
        st.error(f"Cannot reach the API at {API}. Is it running?")


main()
