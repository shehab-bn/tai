package com.toshost.tosai;

import android.content.Context;
import android.text.InputType;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;

final class CloudSignIn {
    interface Submit { void signIn(String address, String email, String password); }

    CloudSignIn(Context context, LinearLayout panel, String lastOrigin, Submit submit) {
        var origin = field(context, panel, "Cloud HTTPS origin", InputType.TYPE_TEXT_VARIATION_URI);
        origin.setText(lastOrigin);
        var email = field(context, panel, "Email", InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
        var password = field(context, panel, "Password", InputType.TYPE_TEXT_VARIATION_PASSWORD);
        var button = new Button(context);
        button.setText("Sign in");
        button.setOnClickListener(view -> {
            String secret = password.getText().toString();
            password.setText("");
            submit.signIn(origin.getText().toString(), email.getText().toString(), secret);
        });
        panel.addView(button);
    }

    private static EditText field(Context context, LinearLayout panel, String hint, int variation) {
        var field = new EditText(context);
        field.setHint(hint);
        field.setInputType(InputType.TYPE_CLASS_TEXT | variation);
        field.setSaveEnabled(false);
        panel.addView(field);
        return field;
    }
}
