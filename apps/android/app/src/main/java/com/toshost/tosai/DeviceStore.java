package com.toshost.tosai;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

final class DeviceStore {
    private static final String KEY = "tosai-cloud-device-v1";
    private final SharedPreferences prefs;

    DeviceStore(Context context) {
        prefs = context.getSharedPreferences("cloud", Context.MODE_PRIVATE);
    }

    String origin() { return prefs.getString("origin", ""); }

    private SecretKey key() throws Exception {
        KeyStore keys = KeyStore.getInstance("AndroidKeyStore");
        keys.load(null);
        if (keys.containsAlias(KEY)) return (SecretKey) keys.getKey(KEY, null);
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(KEY, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build());
        return generator.generateKey();
    }

    String load() throws Exception {
        String ciphertext = prefs.getString("token", null);
        if (ciphertext == null) return null;
        var cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, decode(prefs.getString("iv", ""))));
        cipher.updateAAD(origin().getBytes(StandardCharsets.UTF_8));
        return new String(cipher.doFinal(decode(ciphertext)), StandardCharsets.UTF_8);
    }

    void save(String origin, String token) throws Exception {
        var cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key());
        cipher.updateAAD(origin.getBytes(StandardCharsets.UTF_8));
        byte[] ciphertext = cipher.doFinal(token.getBytes(StandardCharsets.UTF_8));
        if (!prefs.edit().putString("origin", origin).putString("iv", encode(cipher.getIV()))
                .putString("token", encode(ciphertext)).commit()) {
            throw new IllegalStateException("Could not save the device credential.");
        }
    }

    String chat() { return prefs.getString("chat", null); }

    void setChat(String chat) { prefs.edit().putString("chat", chat).apply(); }

    void clear() {
        prefs.edit().remove("token").remove("iv").remove("chat").apply();
    }

    private static String encode(byte[] bytes) { return Base64.encodeToString(bytes, Base64.NO_WRAP); }
    private static byte[] decode(String value) { return Base64.decode(value, Base64.NO_WRAP); }
}
