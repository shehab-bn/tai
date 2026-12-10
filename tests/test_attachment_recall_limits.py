import base64
import time
from contextlib import closing
from types import SimpleNamespace

import pytest

from tosai.core import tenancy
from tosai.orchestrator import fallback, router, state
from test_attachment_send import assign, route, stored
from test_attachments import clients


def wait_for_turn(sid, org):
    for _ in range(100):
        events = state.events(sid, 0, org)
        if not events["busy"]:
            return events
        time.sleep(0.01)
    pytest.fail("Chat turn did not finish")


def test_recall_trims_oldest_to_fit_route_but_keeps_new_images(clients, monkeypatch):
    client, url, (alice, _, _), org, _ = clients
    sid = url.rsplit("/", 1)[1]
    owner = "alice@example.invalid"
    older = stored(org, sid, owner, "image", b"older")
    newer = stored(org, sid, owner, "image", b"newer")
    vision = route("one-image", vision=True, max_images=1)
    assign(org, ["default", vision], 100_000)
    session = state.get(sid, owner, org)
    session.messages.extend([
        {"role": "user", "content": "First", "attachment_ids": [older]},
        {"role": "user", "content": "Second", "attachment_ids": [newer]},
    ])
    session.save()
    seen = []

    async def answer(params, messages, *args):
        seen.append(messages)
        return SimpleNamespace(content="ok", tool_calls=[]), None

    monkeypatch.setattr(fallback, "response", answer)
    assert client.post(url + "/messages", headers=alice, json={"text": "Follow up"}).status_code == 202
    assert "left out to fit" in str(wait_for_turn(sid, org))
    prompt, = seen
    images = [part["image_url"]["url"] for message in prompt if isinstance(message["content"], list)
              for part in message["content"] if part["type"] == "image_url"]
    assert len(images) == 1 and base64.b64decode(images[0].split(",")[1]) == b"newer"
    assert client.post(url + "/messages", headers=alice, json={
        "text": "Both", "attachment_ids": [older, newer],
    }).status_code == 422
    assign(org, ["default"], 100_000)
    assert client.post(url + "/messages", headers=alice, json={"text": "Follow up again"}).status_code == 202
    assert "left out to fit" in str(wait_for_turn(sid, org))
    assert all(isinstance(message["content"], str) for message in seen[-1])


def test_quota_rechecked_when_compaction_replaces_deleted_image(clients, monkeypatch):
    client, url, (alice, _, _), org, _ = clients
    sid = url.rsplit("/", 1)[1]
    owner = "alice@example.invalid"
    older = stored(org, sid, owner, "pdf", b"original", "word " * 2200)
    newer = stored(org, sid, owner, "image", b"newer")
    vision = route("quota-vision", vision=True, max_images=1)
    assign(org, ["default", vision], 2500, attachment_memory_tokens=3000)
    session = state.get(sid, owner, org)
    session.messages.extend([
        {"role": "user", "content": "Earlier", "attachment_ids": [older]},
        {"role": "user", "content": "Latest", "attachment_ids": [newer]},
    ])
    session.save()
    compacted = []

    async def compact(messages, **kwargs):
        assert kwargs["extra_tokens"] == 2048
        with closing(tenancy.connect()) as con, con:
            con.execute("DELETE FROM chat_attachments WHERE id=? AND org_id=?", (newer, org))
        compacted.append(True)
        return [messages[0], {"role": "user", "content": "Summary", "attachment_ids": [older, newer]},
                messages[-1]]

    monkeypatch.setattr(router, "compact", compact)
    monkeypatch.setattr(router, "complete", lambda *a, **k: pytest.fail("Over-budget prompt dispatched"))
    assert client.post(url + "/messages", headers=alice, json={"text": "Follow up"}).status_code == 202
    events = str(wait_for_turn(sid, org))
    assert compacted and "no longer available" in events and "monthly token budget" in events
