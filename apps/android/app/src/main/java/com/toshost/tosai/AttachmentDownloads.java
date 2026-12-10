package com.toshost.tosai;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.widget.Button;
import android.widget.LinearLayout;
import java.util.List;
import java.util.function.BooleanSupplier;
import org.json.JSONObject;

final class AttachmentDownloads {
    final LinearLayout view;
    private final Activity activity;
    private final BooleanSupplier busy;
    private String selected;

    AttachmentDownloads(Activity activity, BooleanSupplier busy) {
        this.activity = activity;
        this.busy = busy;
        view = new LinearLayout(activity);
        view.setOrientation(LinearLayout.VERTICAL);
    }

    void receive(Uri destination, CloudApi api, String chat, String token,
                 java.util.function.Consumer<ChatActivity.Task> work) {
        String id = selected;
        selected = null;
        if (destination != null && id != null) work.accept(() -> save(destination, api, chat, id, token));
    }

    void show(List<JSONObject> files) {
        view.removeAllViews();
        for (JSONObject file : files) {
            var download = new Button(activity);
            String name = file.optString("name");
            download.setText("Download " + name);
            download.setOnClickListener(button -> {
                if (busy.getAsBoolean()) return;
                selected = file.optString("id");
                var picker = new Intent(Intent.ACTION_CREATE_DOCUMENT);
                picker.setType("application/octet-stream");
                picker.addCategory(Intent.CATEGORY_OPENABLE);
                picker.putExtra(Intent.EXTRA_TITLE, name);
                activity.startActivityForResult(picker, 2);
            });
            view.addView(download);
        }
    }

    void save(Uri destination, CloudApi api, String chat, String id, String token) throws Exception {
        try (var output = activity.getContentResolver().openOutputStream(destination)) {
            if (output == null) throw new IllegalArgumentException("Could not open the destination.");
            api.download(chat, id, token, output);
        }
    }
}
