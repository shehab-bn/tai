package com.toshost.tosai;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import java.util.ArrayList;
import java.util.List;

final class AttachmentPicker {
    static void controls(android.widget.LinearLayout panel, java.util.function.BooleanSupplier busy,
                         java.util.function.BooleanSupplier pending,
                         Runnable attach, Runnable retry, Runnable remove, Runnable cancel) {
        button(panel, "Attach files", () -> {
            if (!busy.getAsBoolean() && !pending.getAsBoolean()) attach.run();
        });
        button(panel, "Retry upload", () -> {
            if (!busy.getAsBoolean() && pending.getAsBoolean()) retry.run();
        });
        button(panel, "Remove attachments", () -> {
            if (!busy.getAsBoolean() && pending.getAsBoolean()) remove.run();
        });
        button(panel, "Cancel transfer", cancel);
    }

    private static void button(android.widget.LinearLayout panel, String label, Runnable action) {
        var button = new android.widget.Button(panel.getContext());
        button.setText(label);
        button.setOnClickListener(view -> action.run());
        panel.addView(button);
    }

    static void open(Activity activity) {
        var picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        picker.setType("*/*");
        picker.addCategory(Intent.CATEGORY_OPENABLE);
        picker.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        activity.startActivityForResult(picker, 1);
    }

    static List<Uri> selected(Intent selection) {
        var files = new ArrayList<Uri>();
        var items = selection.getClipData();
        if (items != null) {
            for (int i = 0; i < items.getItemCount(); i++) files.add(items.getItemAt(i).getUri());
        } else if (selection.getData() != null) {
            files.add(selection.getData());
        }
        return files;
    }
}
