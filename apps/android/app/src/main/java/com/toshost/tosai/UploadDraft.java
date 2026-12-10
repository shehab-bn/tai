package com.toshost.tosai;

import android.content.ContentResolver;
import android.net.Uri;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.List;
import java.util.UUID;
import org.json.JSONArray;
import org.json.JSONObject;

final class UploadDraft {
    final File body;
    private final File receipt;

    UploadDraft(File directory) {
        body = new File(directory, "attachment-body");
        receipt = new File(directory, "attachment-receipt");
    }

    JSONObject load() throws Exception {
        return receipt.isFile() && body.isFile()
                ? new JSONObject(new String(Files.readAllBytes(receipt.toPath()), StandardCharsets.UTF_8)) : null;
    }

    JSONArray upload(CloudApi api, JSONObject pending, String token) throws Exception {
        JSONArray files = api.upload(pending, body, token);
        var ids = new JSONArray();
        for (int i = 0; i < files.length(); i++) {
            JSONObject file = files.getJSONObject(i);
            if (file.optBoolean("unavailable")) return null;
            ids.put(file.getString("id"));
        }
        return ids;
    }

    void clear() {
        receipt.delete();
        body.delete();
    }

    private static String name(ContentResolver resolver, Uri uri) throws Exception {
        try (var cursor = resolver.query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cursor == null || !cursor.moveToFirst()) throw new IllegalArgumentException("File name unavailable.");
            String name = cursor.getString(0);
            if (name == null || name.isEmpty() || name.matches("(?s).*[\\r\\n\"\\\\].*")) {
                throw new IllegalArgumentException("Invalid attachment name.");
            }
            return name;
        }
    }

    JSONObject stage(ContentResolver resolver, List<Uri> files, String chat, JSONObject limits) throws Exception {
        if (files.isEmpty() || files.size() > limits.getInt("attachment_files_per_message")) {
            throw new IllegalArgumentException("Too many attachments for your plan.");
        }
        int cap = Math.max(limits.getInt("attachment_file_bytes"), limits.getInt("attachment_text_bytes"));
        String key = UUID.randomUUID().toString();
        String boundary = "TosAI-" + key;
        var names = new JSONArray();
        clear();
        try {
            try (var output = new FileOutputStream(body)) {
                for (Uri uri : files) {
                    if (!"content".equals(uri.getScheme())) throw new IllegalArgumentException("Invalid document URI.");
                    String name = name(resolver, uri);
                    names.put(name);
                    output.write(("--" + boundary + "\r\nContent-Disposition: form-data; name=\"files\"; filename=\""
                            + name + "\"\r\n\r\n").getBytes(StandardCharsets.UTF_8));
                    try (var input = resolver.openInputStream(uri)) {
                        if (input == null) throw new IllegalArgumentException("Could not open the selected file.");
                        byte[] buffer = new byte[65536];
                        int total = 0;
                        int count;
                        while ((count = input.read(buffer)) != -1) {
                            if (Thread.currentThread().isInterrupted()) throw new InterruptedException();
                            total += count;
                            if (total > cap) throw new IllegalArgumentException("Attachment exceeds your plan's file limit.");
                            output.write(buffer, 0, count);
                        }
                    }
                    output.write("\r\n".getBytes(StandardCharsets.UTF_8));
                }
                output.write(("--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8));
            }
            var pending = new JSONObject().put("key", key).put("chat", chat).put("names", names);
            var file = new android.util.AtomicFile(receipt);
            var output = file.startWrite();
            try {
                output.write(pending.toString().getBytes(StandardCharsets.UTF_8));
                file.finishWrite(output);
            } catch (Exception error) {
                file.failWrite(output);
                throw error;
            }
            return pending;
        } catch (Exception error) {
            clear();
            throw error;
        }
    }
}
