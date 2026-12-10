package com.toshost.tosai;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.text.InputType;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONObject;

public final class ChatActivity extends Activity {
    private final java.util.concurrent.ExecutorService worker = Executors.newSingleThreadExecutor();
    private DeviceStore store;
    private LinearLayout panel;
    private TextView status;
    private CloudApi api;
    private String token;
    private String chat;
    private boolean busy;
    private boolean signingOut;
    private JSONArray routes;
    private JSONObject limits;
    private UploadDraft draft;
    private JSONObject pending;
    private JSONArray uploaded = new JSONArray();
    private Spinner models;
    private TextView attachments;
    private AttachmentDownloads downloads;
    private TextView transcript;


    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store = new DeviceStore(this);
        draft = new UploadDraft(getNoBackupFilesDir());
        showLogin("");
        work(() -> {
            String saved = store.load();
            if (saved != null) connect(new CloudApi(store.origin()), saved);
        });
    }

    @Override protected void onDestroy() {
        if (api != null) api.cancelTransfer();
        worker.shutdownNow();
        super.onDestroy();
    }

    private void layout(String message) {
        panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        int padding = Math.round(20 * getResources().getDisplayMetrics().density);
        panel.setPadding(padding, padding, padding, padding);
        setContentView(panel);
        status = new TextView(this);
        status.setText(message);
        panel.addView(status);
    }

    private EditText field(String hint, int inputType) {
        var field = new EditText(this);
        field.setHint(hint);
        field.setInputType(inputType);
        field.setSaveEnabled(false);
        panel.addView(field);
        return field;
    }

    private void button(String label, Runnable action) {
        var button = new Button(this);
        button.setText(label);
        button.setOnClickListener(view -> { if (!busy && !signingOut) action.run(); });
        panel.addView(button);
    }

    private void showLogin(String message) {
        token = null;
        chat = null;
        layout(message);
        new CloudSignIn(this, panel, store.origin(), (address, email, password) -> {
            if (!busy) work(() -> {
                var target = new CloudApi(address);
                var credentials = new JSONObject().put("email", email).put("password", password);
                String credential = target.json("auth/device/login", null, credentials).getString("token");
                draft.clear();
                store.setChat(null);
                store.save(target.origin.toString(), credential);
                connect(target, credential);
            });
        });
    }

    private void connect(CloudApi target, String saved) throws Exception {
        JSONArray available = target.routes(saved);
        JSONObject plan = target.json("auth/device/attachment-limits", saved, null);
        JSONObject resumed = draft.load();
        String savedChat = store.chat();
        runOnUiThread(() -> {
            limits = plan;
            pending = resumed;
            chat = pending == null ? savedChat : pending.optString("chat");
            api = target;
            token = saved;
            routes = available;
            showChat();

        });
        String restored = resumed == null ? savedChat : resumed.optString("chat");
        if (restored != null && !restored.isEmpty()) {
            try {
                new ChatHistory().refresh(restored, target, saved,
                        text -> runOnUiThread(() -> transcript.setText(text)),
                        files -> runOnUiThread(() -> downloads.show(files)));
            } catch (CloudApi.HttpError error) {
                if (error.status != 404) throw error;
                store.setChat(null);
                runOnUiThread(() -> { clearDraft(); chat = null; showChat(); });
            }
        }
    }

    private void showChat() {
        layout("");
        var labels = new ArrayList<String>();
        for (int i = 0; i < routes.length(); i++) labels.add(routes.optJSONObject(i).optString("label"));
        models = new Spinner(this);
        models.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, labels));
        panel.addView(models);
        button("New chat", () -> { clearDraft(); store.setChat(null); chat = null; showChat(); });
        var signOut = new Button(this);
        signOut.setText("Sign out");
        signOut.setOnClickListener(view -> signOut());
        panel.addView(signOut);
        attachments = new TextView(this);
        panel.addView(attachments);
        refreshAttachments();
        downloads = new AttachmentDownloads(this, () -> busy || signingOut);
        panel.addView(downloads.view);
        AttachmentPicker.controls(panel, () -> busy || signingOut, () -> pending != null, () -> AttachmentPicker.open(this),
                () -> work(this::upload), () -> { clearDraft(); refreshAttachments(); }, api::cancelTransfer);
        var scroll = new ScrollView(this);
        transcript = new TextView(this);
        transcript.setTextIsSelectable(true);
        scroll.addView(transcript);
        panel.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        var input = field("Message", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        button("Send", () -> {
            int choice = models.getSelectedItemPosition();
            String message = input.getText().toString();
            if (choice < 0 || message.trim().isEmpty()) return;
            String profile = routes.optJSONObject(choice).optString("profile");
            work(() -> send(profile, message, input));
        });
    }

    private void signOut() {
        if (signingOut || token == null) return;
        signingOut = true;
        var target = api;
        String credential = token;
        target.stopTransfers();
        worker.execute(() -> {
            clearDraft();
            store.clear();
            String error = "";
            try {
                target.json("auth/device/logout", credential, new JSONObject());
            } catch (Exception failure) {
                error = "Signed out locally. Could not revoke the server session.";
            }
            String notice = error;
            runOnUiThread(() -> {
                showLogin(notice);
                signingOut = false;
                busy = false;
            });
        });
    }

    @Override protected void onActivityResult(int request, int result, Intent selection) {
        super.onActivityResult(request, result, selection);
        if (result != RESULT_OK || selection == null || busy || signingOut || token == null) return;
        if (request == 2) {
            downloads.receive(selection.getData(), api, chat, token, this::work);
            return;
        }
        if (request != 1) return;
        var files = AttachmentPicker.selected(selection);
        if (files.isEmpty() || models.getSelectedItemPosition() < 0) return;
        String profile = routes.optJSONObject(models.getSelectedItemPosition()).optString("profile");
        work(() -> {
            ensureChat(profile);
            pending = draft.stage(getContentResolver(), files, chat, limits);
            runOnUiThread(this::refreshAttachments);
            upload();
        });
    }

    private void clearDraft() {
        draft.clear();
        pending = null;
        uploaded = new JSONArray();
    }

    private void refreshAttachments() {
        attachments.setText("Up to " + limits.optInt("attachment_files_per_message") + " files. Image/PDF: "
                + limits.optInt("attachment_file_bytes") + " bytes; text: "
                + limits.optInt("attachment_text_bytes") + " bytes."
                + (pending == null ? "" : "\n" + pending.optJSONArray("names")));
        models.setEnabled(chat == null);
    }

    private void upload() throws Exception {
        uploaded = draft.upload(api, pending, token);
        if (uploaded == null) {
            clearDraft();
            runOnUiThread(this::refreshAttachments);
            throw new IllegalArgumentException("A previously uploaded file is no longer available.");
        }
    }

    private void ensureChat(String profile) throws Exception {
        if (chat == null) {
            String id = api.json("sessions", token, new JSONObject().put("profile", profile)).getString("id");
            if (!id.matches("[A-Za-z0-9-]+")) throw new IllegalArgumentException("Invalid chat identifier.");
            chat = id;
            store.setChat(id);
            runOnUiThread(() -> models.setEnabled(false));
        }
    }

    private void send(String profile, String text, EditText input) throws Exception {
        ensureChat(profile);
        String path = "sessions/" + chat;
        if (pending != null && uploaded.length() == 0) upload();
        api.json(path + "/messages", token, new JSONObject().put("text", text).put("attachment_ids", uploaded));
        clearDraft();
        runOnUiThread(() -> { if (input.getText().toString().equals(text)) input.setText(""); refreshAttachments(); });
        refreshChat(transcript);
    }

    private void refreshChat(TextView transcript) throws Exception {
        new ChatHistory().refresh(chat, api, token, text -> runOnUiThread(() -> transcript.setText(text)),
                files -> runOnUiThread(() -> downloads.show(files)));
    }

    interface Task { void run() throws Exception; }

    private void work(Task task) {
        if (signingOut) return;
        busy = true;
        status.setText("Working…");
        worker.execute(() -> {
            try {
                task.run();
                runOnUiThread(() -> status.setText(""));
            } catch (CloudApi.HttpError error) {
                if (error.status == 401) {
                    clearDraft();
                    store.clear();
                    runOnUiThread(() -> showLogin(error.getMessage()));
                } else {
                    runOnUiThread(() -> status.setText(error.getMessage()));
                }
            } catch (IllegalArgumentException error) {
                runOnUiThread(() -> status.setText(error.getMessage()));
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            } catch (Exception error) {
                runOnUiThread(() -> status.setText("Could not complete the request. Check the Cloud origin and connection."));
            } finally {
                runOnUiThread(() -> busy = false);
            }
        });
    }
}
