"""Build a bounded public snapshot without exporting privileged chat context."""
import base64
import json

from fastapi import HTTPException

from . import attachment_store, state
from .attachment_content import _reject_secret
from .attachment_parser import IMAGE_MIMES

MAX_TEXT = 128 * 1024
MAX_FILES = 512 * 1024
SAFE_EVENTS = {"user", "assistant", "assistant_delta", "assistant_resumed", "done", "model_switched",
               "attachment_notice", "error"}


def build(con, chat, org, email, messages, images, downloads):
    state.project_tables(con)
    project = con.execute("SELECT 1 FROM api_project_chats WHERE chat_id=?", (chat,)).fetchone()
    if project or any(item.get("role") == "tool" or item.get("tool_calls")
                      or item.get("web_derived") or item.get("personalization_derived") for item in messages):
        raise HTTPException(422, "This chat contains private project, tool, or personalization context.")
    rows = con.execute("SELECT event FROM api_events WHERE org_id=? AND chat_id=? ORDER BY id", (org, chat))
    shared = []
    text_total = files_total = 0
    if images or downloads:
        attachment_store._setup(con)
    for (event,) in rows:
        item = json.loads(event)
        if item.get("private"):
            break
        if item["type"] not in SAFE_EVENTS or item.get("web_derived"):
            raise HTTPException(422, "This chat contains private tool activity.")
        if item["type"] not in {"user", "assistant"}:
            continue
        text = item.get("text", "")
        text_total += len(text.encode())
        if text_total > MAX_TEXT or len(shared) >= 200:
            raise HTTPException(413, "This chat is too large to share.")
        try:
            _reject_secret(text)
        except HTTPException:
            raise HTTPException(422, "This chat appears to contain credentials.") from None
        files = []
        if images or downloads:
            for aid in item.get("attachment_ids", ()):
                scope = org, chat, email
                metadata = con.execute("""
                    SELECT mime,size FROM chat_attachments
                    WHERE org_id=? AND chat_id=? AND user=? AND id=?""", (*scope, aid)).fetchone()
                if not metadata:
                    continue
                mime, size = metadata
                raster = mime in IMAGE_MIMES.values()
                downloadable = mime in {"text/plain", "text/markdown", "text/csv"} or raster
                if not (raster and images or downloadable and downloads):
                    continue
                if files_total + size > MAX_FILES or len(files) >= 10:
                    raise HTTPException(413, "This chat has too many attachment bytes to share.")
                name, mime, content = attachment_store.get(con, scope, aid, download=True)
                try:
                    _reject_secret(name)
                    if not raster:
                        _reject_secret(content.decode("utf-8"))
                except (HTTPException, UnicodeError):
                    raise HTTPException(422, "A shared attachment appears to contain credentials.") from None
                files_total += len(content)
                files.append({"name": name, "mime": mime, "inline": raster and images,
                              "download": downloads, "base64": base64.b64encode(content).decode("ascii")})
        shared.append({"role": item["type"], "text": text, "files": files})
    if not shared:
        raise HTTPException(422, "There are no public messages to share.")
    return shared
