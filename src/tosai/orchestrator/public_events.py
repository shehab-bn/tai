"""Filter provider metadata at every public chat event boundary."""


def visible(batch):
    return {**batch, "events": [
        {**event, "model": "TosAI"}
        if ("model" in event and event.get("type") in {"assistant", "assistant_delta"}
            and not event.get("display_model")) else event
        for event in batch["events"]
    ]}
