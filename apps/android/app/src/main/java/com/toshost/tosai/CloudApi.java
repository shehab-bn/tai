package com.toshost.tosai;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONArray;
import org.json.JSONObject;
import org.json.JSONTokener;

final class CloudApi {
    static final class HttpError extends Exception {
        final int status;
        HttpError(int status) {
            super(status == 426 ? "Update TosAI to continue." :
                  status == 401 ? "Sign-in failed or your session expired." :
                  "TosAI returned HTTP " + status + ".");
            this.status = status;
        }
    }

    final URI origin;
    private volatile HttpsURLConnection transfer;

    private volatile boolean signingOut;

    void stopTransfers() {
        signingOut = true;
        cancelTransfer();
    }

    void cancelTransfer() {
        var connection = transfer;
        if (connection != null) connection.disconnect();
    }

    CloudApi(String raw) throws Exception {
        URI url = new URI(raw.trim());
        if (!"https".equals(url.getScheme()) || url.getHost() == null ||
                url.getRawUserInfo() != null || url.getRawQuery() != null ||
                url.getRawFragment() != null || !url.getRawPath().matches("/?")) {
            throw new IllegalArgumentException("Enter the HTTPS origin of TosAI Cloud.");
        }
        origin = new URI("https", null, url.getHost(), url.getPort(), null, null, null);
    }

    JSONObject json(String path, String token, JSONObject body) throws Exception {
        return (JSONObject) request(path, token, body);
    }

    JSONArray routes(String token) throws Exception {
        return (JSONArray) request("model-routes", token, null);
    }

    JSONArray attachments(String chat, JSONArray ids, String token) throws Exception {
        var query = new StringBuilder();
        for (int i = 0; i < ids.length(); i++) {
            String id = ids.getString(i);
            if (!id.matches("[a-f0-9]{32}")) throw new IllegalArgumentException("Invalid attachment identifier.");
            query.append(i == 0 ? "?" : "&").append("ids=").append(id);
        }
        return (JSONArray) request("sessions/" + chat + "/attachments" + query, token, null);
    }

    void download(String chat, String id, String token, java.io.OutputStream output) throws Exception {
        if (!chat.matches("[a-f0-9]{12}") || !id.matches("[a-f0-9]{32}")) {
            throw new IllegalArgumentException("Invalid attachment identifier.");
        }
        var connection = connection("sessions/" + chat + "/attachments/" + id, token);
        transfer = connection;
        try {
            if (signingOut) throw new InterruptedException();
            int status = connection.getResponseCode();
            if (status != 200) throw new HttpError(status);
            try (var input = connection.getInputStream()) {
                byte[] buffer = new byte[65536];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    if (signingOut || Thread.currentThread().isInterrupted()) throw new InterruptedException();
                    output.write(buffer, 0, count);
                }
            }
        } finally {
            transfer = null;
            connection.disconnect();
        }
    }

    private HttpsURLConnection connection(String path, String token) throws Exception {
        var connection = (HttpsURLConnection) origin.resolve("/api/" + path).toURL().openConnection();
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout(10_000);
        connection.setReadTimeout(20_000);
        connection.setRequestProperty("X-TosAI-Platform", "android");
        connection.setRequestProperty("X-TosAI-App-Build", "1");
        if (token != null) connection.setRequestProperty("Authorization", "Bearer " + token);
        return connection;
    }

    private Object request(String path, String token, JSONObject body) throws Exception {
        return request(path, token, body, null, null);
    }

    JSONArray upload(JSONObject pending, java.io.File file, String token) throws Exception {
        return (JSONArray) request("sessions/" + pending.getString("chat") + "/attachments",
                token, null, pending.getString("key"), file);
    }

    private Object request(String path, String token, JSONObject body, String key, java.io.File file) throws Exception {
        if (signingOut && !path.equals("auth/device/logout")) throw new InterruptedException();
        var connection = connection(path, token);
        if (file != null) transfer = connection;
        try {
            if (file != null) {
                if (signingOut) throw new InterruptedException();
                connection.setRequestProperty("X-TosAI", "1");
                connection.setRequestProperty("Idempotency-Key", key);
                connection.setRequestProperty("Content-Type", "multipart/form-data; boundary=TosAI-" + key);
                connection.setRequestMethod("POST");
                connection.setDoOutput(true);
                connection.setFixedLengthStreamingMode(file.length());
                connection.setReadTimeout(120_000);
                try (var input = new java.io.FileInputStream(file); var output = connection.getOutputStream()) {
                    byte[] buffer = new byte[65536];
                    int count;
                    while ((count = input.read(buffer)) != -1) {
                        if (signingOut || Thread.currentThread().isInterrupted()) throw new InterruptedException();
                        output.write(buffer, 0, count);
                    }
                }
            }
            if (body != null) {
                connection.setRequestProperty("X-TosAI", "1");
                connection.setRequestMethod("POST");
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json");
                try (var output = connection.getOutputStream()) {
                    output.write(body.toString().getBytes(StandardCharsets.UTF_8));
                }
            }
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                if (file != null && status != 401 && connection.getErrorStream() != null) {
                    try (var error = connection.getErrorStream()) {
                        byte[] bytes = new byte[8192];
                        int size = 0, count;
                        while (size < bytes.length && (count = error.read(bytes, size, bytes.length - size)) > 0) size += count;
                        String detail = new JSONObject(new String(bytes, 0, size, StandardCharsets.UTF_8))
                                .optString("detail");
                        if (!detail.isEmpty()) throw new IllegalArgumentException(detail);
                    } catch (org.json.JSONException ignored) { }
                }
                throw new HttpError(status);
            }
            StringBuilder reply = new StringBuilder();
            try (var reader = new java.io.InputStreamReader(connection.getInputStream(), StandardCharsets.UTF_8)) {
                char[] buffer = new char[4096];
                int count;
                while ((count = reader.read(buffer)) != -1) reply.append(buffer, 0, count);
            }
            return new JSONTokener(reply.toString()).nextValue();
        } finally {
            if (file != null) transfer = null;
            connection.disconnect();
        }
    }
}
