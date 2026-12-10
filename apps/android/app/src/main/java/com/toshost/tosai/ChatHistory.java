package com.toshost.tosai;

import java.util.ArrayList;
import org.json.JSONArray;
import org.json.JSONObject;

final class ChatHistory {
    void refresh(String chat, CloudApi api, String token, java.util.function.Consumer<String> onText,
                 java.util.function.Consumer<ArrayList<JSONObject>> onFiles) throws Exception {
        String path = "sessions/" + chat;
        JSONObject batch;
        do {
            batch = api.json(path + "/events", token, null);
            var lines = new StringBuilder();
            JSONArray events = batch.getJSONArray("events");
            for (int i = 0; i < events.length(); i++) {
                JSONObject event = events.getJSONObject(i);
                switch (event.optString("type")) {
                    case "user": lines.append("You: ").append(event.optString("text")).append("\n\n"); break;
                    case "assistant": case "error": case "attachment_notice":
                        lines.append("TosAI: ").append(event.optString("text")).append("\n\n"); break;
                    case "approval_needed": lines.append("Open TosAI in your browser to review the approval.\n\n"); break;
                    default: break;
                }
            }
            if (!batch.getBoolean("busy")) {
                var files = new ArrayList<JSONObject>();
                var seen = new java.util.HashSet<String>();
                for (int i = 0; i < events.length(); i++) {
                    JSONArray ids = events.getJSONObject(i).optJSONArray("attachment_ids");
                    if (ids == null) continue;
                    var unique = new JSONArray();
                    for (int j = 0; j < ids.length(); j++) if (seen.add(ids.getString(j))) unique.put(ids.getString(j));
                    if (unique.length() == 0) continue;
                    JSONArray metadata = api.attachments(chat, unique, token);
                    for (int j = 0; j < metadata.length(); j++) files.add(metadata.getJSONObject(j));
                }
                onFiles.accept(files);
            }
            onText.accept(lines.toString());
            if (batch.getBoolean("busy")) Thread.sleep(1000);
        } while (batch.getBoolean("busy"));
    }

}
