package app.omnihub.remote;

import android.util.Base64;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.text.Normalizer;
import java.util.Arrays;
import java.util.zip.GZIPInputStream;
import java.util.zip.GZIPOutputStream;
import javax.crypto.Cipher;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;

/** Locks what leaves this device with the person's passphrase. The same as backend/omnihub/locked.py, so both can read each other's data. */
final class Locked {
    private Locked() {}

    static String b64(byte[] raw) { return Base64.encodeToString(raw, Base64.NO_WRAP); }
    static byte[] bytes(String b64) { return Base64.decode(b64, Base64.NO_WRAP); }

    static String derive(String words, String salt, int rounds) throws GeneralSecurityException {
        if (rounds < 100_000 || rounds > 10_000_000) throw new GeneralSecurityException("This data was not made by OmniHub.");
        String text = b64(Normalizer.normalize(words.trim(), Normalizer.Form.NFKC).getBytes(StandardCharsets.UTF_8)); // plain letters only, so every device reads it the same way
        return b64(SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(new PBEKeySpec(text.toCharArray(), bytes(salt), rounds, 256)).getEncoded());
    }

    static String seal(String key, String text, String about) throws GeneralSecurityException, IOException {
        ByteArrayOutputStream small = new ByteArrayOutputStream();
        try (GZIPOutputStream z = new GZIPOutputStream(small)) { z.write(text.getBytes(StandardCharsets.UTF_8)); }
        byte[] nonce = new byte[12];
        new SecureRandom().nextBytes(nonce);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(bytes(key), "AES"), new GCMParameterSpec(128, nonce));
        c.updateAAD(about.getBytes(StandardCharsets.UTF_8));
        byte[] shut = c.doFinal(small.toByteArray()), out = Arrays.copyOf(nonce, 12 + shut.length);
        System.arraycopy(shut, 0, out, 12, shut.length);
        return b64(out);
    }

    static String unseal(String key, String data, String about) throws IOException {
        try {
            byte[] raw = bytes(data);
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE, new SecretKeySpec(bytes(key), "AES"), new GCMParameterSpec(128, raw, 0, 12));
            c.updateAAD(about.getBytes(StandardCharsets.UTF_8));
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try (GZIPInputStream z = new GZIPInputStream(new ByteArrayInputStream(c.doFinal(raw, 12, raw.length - 12)))) {
                byte[] buf = new byte[32768];
                for (int n; (n = z.read(buf)) > 0; ) out.write(buf, 0, n);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } catch (GeneralSecurityException | IllegalArgumentException e) {
            throw new IOException("wrong");
        }
    }
}
