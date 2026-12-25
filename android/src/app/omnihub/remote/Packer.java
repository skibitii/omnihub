package app.omnihub.remote;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Rect;
import android.graphics.RectF;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.math.BigInteger;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.PrivateKey;
import java.security.Signature;
import java.security.cert.Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Date;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.zip.CRC32;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;
import java.util.zip.ZipOutputStream;
import javax.security.auth.x500.X500Principal;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Makes an installable app from a web app folder, on the device itself. The PC version is backend/omnihub/apk.py. */
final class Packer {
    private static final String KEY = "app-signing";
    private static final int SIZE = 432, INNER = 288;
    private static final Map<String, List<String>> PERMISSIONS = new HashMap<>();
    static {
        PERMISSIONS.put("camera", Arrays.asList("CAMERA"));
        PERMISSIONS.put("microphone", Arrays.asList("RECORD_AUDIO", "MODIFY_AUDIO_SETTINGS"));
        PERMISSIONS.put("location", Arrays.asList("ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION"));
    }

    static JSONObject build(Context c, File folder, File icon, JSONObject a, File target) throws Exception {
        String name = name(a), pkg = id(a, name);
        start(folder);
        String version = a.optString("version");
        Set<String> allowed = new HashSet<>();
        JSONArray asked = a.optJSONArray("permissions");
        for (int i = 0; asked != null && i < asked.length(); i++) {
            List<String> p = PERMISSIONS.get(asked.getString(i));
            if (p == null) throw new IOException("Unknown permission: " + asked.getString(i));
            for (String s : p) allowed.add("android.permission." + s);
        }
        int turn = "portrait".equals(a.optString("orientation")) ? 1 : "landscape".equals(a.optString("orientation")) ? 6 : -1;
        if (icon == null && new File(folder, "icon.png").isFile()) icon = new File(folder, "icon.png");

        Bitmap front = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888);
        int back = icon(front, icon, a.optString("symbol").trim(), name, color(a));
        Bitmap plain = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888);
        plain.eraseColor(back);

        Map<String, byte[]> parts = new HashMap<>();
        List<String> order = new ArrayList<>();
        try (ZipInputStream in = new ZipInputStream(c.getAssets().open("template.bin"))) {
            for (ZipEntry e; (e = in.getNextEntry()) != null; ) {
                byte[] data = all(in);
                if (e.getName().equals("AndroidManifest.xml")) data = new BinaryXml(data).fill(pkg, name, version.isEmpty() ? "1.0" : version, allowed, turn);
                else if (e.getName().endsWith("/icon_front.png")) data = png(front);
                else if (e.getName().endsWith("/icon_back.png")) data = png(plain);
                parts.put(e.getName(), data);
                order.add(e.getName());
            }
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(out)) {
            // Android reads this file straight from the APK, so it is stored as it is. As the first file it starts at byte 44,
            // on the 4-byte boundary Android insists on. A date before 1980 would add bytes in between.
            byte[] table = parts.remove("resources.arsc");
            ZipEntry first = new ZipEntry("resources.arsc");
            first.setTime(1577880000000L);
            first.setMethod(ZipEntry.STORED);
            first.setSize(table.length);
            first.setCompressedSize(table.length);
            CRC32 crc = new CRC32();
            crc.update(table);
            first.setCrc(crc.getValue());
            zip.putNextEntry(first);
            zip.write(table);
            for (String n : order) if (parts.containsKey(n)) add(zip, n, parts.get(n));
            web(zip, folder, folder.getCanonicalPath() + File.separator, "assets/www/");
        }
        byte[] raw = out.toByteArray();
        if ((30 + (raw[26] & 255) + (raw[28] & 255) + ((raw[29] & 255) << 8)) % 4 != 0) throw new IOException("The app could not be packed for this version of Android.");
        byte[] signed = sign(raw);
        save(target, signed);
        return new JSONObject().put("package", pkg).put("size", signed.length);
    }

    private static final int[] ICONS = {16, 24, 32, 48, 64, 128, 256};
    private static final String SLOT = "OMNIHUB_APP_NAME________________________________________________"; // 64 letters

    /** Makes a Windows program: a finished shell with this app's icon and name, and the app itself as a zip at the end. Same as build_exe in makeapp.py. */
    static JSONObject windows(Context c, File folder, File icon, JSONObject a, File target) throws Exception {
        String name = name(a), pkg = id(a, name);
        start(folder);
        if (icon == null && new File(folder, "icon.png").isFile()) icon = new File(folder, "icon.png");
        Bitmap front = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888), art = Bitmap.createBitmap(324, 324, Bitmap.Config.ARGB_8888);
        art.eraseColor(icon(front, icon, a.optString("symbol").trim(), name, color(a)));
        new Canvas(art).drawBitmap(front, -54, -54, null);
        byte[] shell;
        try (InputStream in = c.getAssets().open("windows.bin")) { shell = all(in); }
        for (int s : ICONS) {
            byte[] image = png(Bitmap.createScaledBitmap(art, s, s, true)), mark = String.format(java.util.Locale.ROOT, "OMNIHUB_ICON_%03d", s).getBytes(StandardCharsets.US_ASCII);
            System.arraycopy(image, 0, shell, find(shell, mark, 0), image.length);
        }
        byte[] slot = SLOT.getBytes(StandardCharsets.UTF_16LE), label = Arrays.copyOf((name.length() > 30 ? name.substring(0, 30) : name).getBytes(StandardCharsets.UTF_16LE), slot.length);
        for (int at = 0; (at = find(shell, slot, at)) >= 0; at += slot.length) System.arraycopy(label, 0, shell, at, slot.length);
        ByteArrayOutputStream pack = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(pack)) {
            add(zip, "omnihub.json", new JSONObject().put("name", name).put("id", pkg).put("version", a.optString("version", "1.0")).put("pc", a.optBoolean("pc_access"))
                .put("width", a.optInt("width", 1100)).put("height", a.optInt("height", 780)).toString().getBytes(StandardCharsets.UTF_8));
            web(zip, folder, folder.getCanonicalPath() + File.separator, "app/");
        }
        byte[] done = join(shell, pack.toByteArray(), little(4).putInt(pack.size()).array(), "OMNIHUB1".getBytes(StandardCharsets.US_ASCII));
        save(target, done);
        return new JSONObject().put("package", pkg).put("size", done.length);
    }

    /** A website as one zip, ready for any web host. */
    static JSONObject site(File folder, File target) throws Exception {
        start(folder);
        ByteArrayOutputStream pack = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(pack)) { web(zip, folder, folder.getCanonicalPath() + File.separator, ""); }
        save(target, pack.toByteArray());
        return new JSONObject().put("size", pack.size());
    }

    private static int find(byte[] data, byte[] what, int from) {
        outer:
        for (int i = from; i <= data.length - what.length; i++) {
            for (int k = 0; k < what.length; k++) if (data[i + k] != what[k]) continue outer;
            return i;
        }
        return -1;
    }

    private static String name(JSONObject a) throws JSONException, IOException {
        String name = a.getString("name").trim().replaceAll("\\s+", " ");
        if (name.isEmpty()) throw new IOException("The app needs a name.");
        return name;
    }

    private static String id(JSONObject a, String name) throws IOException {
        String slug = name.toLowerCase().replaceAll("[^a-z0-9]+", "");
        if (slug.isEmpty()) slug = "app";
        if (!Character.isLetter(slug.charAt(0))) slug = "a" + slug;
        String pkg = a.optString("package").trim();
        if (pkg.isEmpty()) pkg = "app.made." + slug;
        if (!pkg.matches("[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)+")) throw new IOException("The package must look like com.example.app, in small letters.");
        return pkg;
    }

    private static int color(JSONObject a) {
        String color = a.optString("color");
        return Color.parseColor(color.matches("#[0-9a-fA-F]{6}") ? color : "#2b3a67");
    }

    private static void start(File folder) throws IOException {
        if (!new File(folder, "index.html").isFile()) throw new IOException("That folder has no index.html. Put the start page there first.");
    }

    private static void save(File target, byte[] data) throws IOException {
        File tmp = new File(target.getPath() + ".tmp");
        try (FileOutputStream f = new FileOutputStream(tmp)) { f.write(data); }
        if (!tmp.renameTo(target)) throw new IOException("The result could not be saved.");
    }

    private static void web(ZipOutputStream zip, File folder, String root, String prefix) throws IOException {
        File[] list = folder.listFiles();
        if (list == null) return;
        Arrays.sort(list);
        for (File f : list) {
            if (f.getName().startsWith(".") || f.getName().equals("node_modules") || f.getName().endsWith(".apk") || f.getName().endsWith(".map")) continue;
            if (!f.getCanonicalPath().startsWith(root)) continue;
            if (f.isDirectory()) web(zip, f, root, prefix + f.getName() + "/");
            else try (InputStream in = new FileInputStream(f)) { add(zip, prefix + f.getName(), all(in)); }
        }
    }

    private static void add(ZipOutputStream zip, String name, byte[] data) throws IOException {
        zip.putNextEntry(new ZipEntry(name));
        zip.write(data);
        zip.closeEntry();
    }

    static byte[] all(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
        return out.toByteArray();
    }

    // icon --------------------------------------------------------------------
    /** Draws the picture, emoji or letter in the middle and returns the colour behind it. */
    private static int icon(Bitmap front, File file, String symbol, String name, int color) {
        Canvas canvas = new Canvas(front);
        Bitmap art = file == null ? null : BitmapFactory.decodeFile(file.getPath());
        if (art != null) {
            float k = (float) INNER / Math.max(art.getWidth(), art.getHeight()), w = art.getWidth() * k, h = art.getHeight() * k;
            canvas.drawBitmap(art, null, new RectF((SIZE - w) / 2, (SIZE - h) / 2, (SIZE + w) / 2, (SIZE + h) / 2), new Paint(Paint.FILTER_BITMAP_FLAG));
            int corner = art.getPixel(1, 1);
            return Color.alpha(corner) > 250 ? corner : color;
        }
        String text = symbol.isEmpty() ? name.substring(0, name.offsetByCodePoints(0, 1)).toUpperCase() : symbol;
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setTextSize(200);
        p.setFakeBoldText(true);
        p.setColor(Color.luminance(color) > 0.45 ? 0xFF18191C : 0xFFFFFFFF);
        Rect box = new Rect();
        p.getTextBounds(text, 0, text.length(), box);
        if (box.width() > 230) p.setTextSize(200f * 230 / box.width());
        p.getTextBounds(text, 0, text.length(), box);
        canvas.drawText(text, SIZE / 2f - box.exactCenterX(), SIZE / 2f - box.exactCenterY(), p);
        return color;
    }

    static byte[] png(Bitmap b) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        b.compress(Bitmap.CompressFormat.PNG, 100, out);
        return out.toByteArray();
    }

    // signature ---------------------------------------------------------------
    private static KeyStore.PrivateKeyEntry key() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (!store.containsAlias(KEY)) {
            KeyPairGenerator g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
            long now = System.currentTimeMillis();
            g.initialize(new KeyGenParameterSpec.Builder(KEY, KeyProperties.PURPOSE_SIGN).setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256).setCertificateSubject(new X500Principal("CN=OmniHub app")).setCertificateSerialNumber(BigInteger.valueOf(now))
                .setCertificateNotBefore(new Date(now - 86400000L)).setCertificateNotAfter(new Date(now + 40L * 365 * 86400000L)).build());
            g.generateKeyPair();
        }
        Certificate cert = store.getCertificate(KEY);
        return new KeyStore.PrivateKeyEntry((PrivateKey) store.getKey(KEY, null), new Certificate[] {cert});
    }

    private static ByteBuffer little(int size) { return ByteBuffer.allocate(size).order(ByteOrder.LITTLE_ENDIAN); }

    private static byte[] join(byte[]... parts) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (byte[] p : parts) out.write(p, 0, p.length);
        return out.toByteArray();
    }

    /** Each part with its length in front. */
    private static byte[] pack(byte[]... parts) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (byte[] p : parts) {
            byte[] n = little(4).putInt(p.length).array();
            out.write(n, 0, 4);
            out.write(p, 0, p.length);
        }
        return out.toByteArray();
    }

    /** APK Signature Scheme v2. */
    private static byte[] sign(byte[] zip) throws Exception {
        int end = zip.length - 22;
        ByteBuffer z = ByteBuffer.wrap(zip).order(ByteOrder.LITTLE_ENDIAN);
        while (z.getInt(end) != 0x06054b50) end--;
        int directory = z.getInt(end + 16);
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        ByteArrayOutputStream digests = new ByteArrayOutputStream();
        int count = 0;
        for (int[] part : new int[][] {{0, directory}, {directory, end}, {end, zip.length}})
            for (int at = part[0]; at < part[1]; at += 1 << 20) {
                int n = Math.min(1 << 20, part[1] - at);
                sha.update(little(5).put((byte) 0xa5).putInt(n).array());
                sha.update(zip, at, n);
                byte[] d = sha.digest();
                digests.write(d, 0, d.length);
                count++;
            }
        sha.update(little(5).put((byte) 0x5a).putInt(count).array());
        byte[] digest = sha.digest(digests.toByteArray());
        KeyStore.PrivateKeyEntry key = key();
        byte[] algorithm = little(4).putInt(0x0201).array(); // ECDSA with SHA-256
        byte[] signed = pack(pack(join(algorithm, pack(digest))), pack(key.getCertificate().getEncoded()), new byte[0]);
        Signature s = Signature.getInstance("SHA256withECDSA");
        s.initSign(key.getPrivateKey());
        s.update(signed);
        byte[] block = pack(pack(pack(signed, pack(join(algorithm, pack(s.sign()))), key.getCertificate().getPublicKey().getEncoded())));
        byte[] pair = join(little(12).putLong(block.length + 4).putInt(0x7109871a).array(), block);
        byte[] size = little(8).putLong(pair.length + 24).array();
        byte[] whole = join(size, pair, size, "APK Sig Block 42".getBytes(StandardCharsets.US_ASCII));
        z.putInt(end + 16, directory + whole.length);
        return join(Arrays.copyOfRange(zip, 0, directory), whole, Arrays.copyOfRange(zip, directory, zip.length));
    }

    // manifest ----------------------------------------------------------------
    /** Android's binary XML, just enough of it to change words, remove elements and set numbers. */
    private static final class BinaryXml {
        private static final int START = 0x0102, END = 0x0103;
        private final List<ByteBuffer> chunks = new ArrayList<>();
        private final List<String> strings = new ArrayList<>();

        BinaryXml(byte[] data) {
            ByteBuffer b = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
            for (int at = b.getShort(2); at < data.length; ) {
                int size = b.getInt(at + 4);
                ByteBuffer chunk = ByteBuffer.wrap(Arrays.copyOfRange(data, at, at + size)).order(ByteOrder.LITTLE_ENDIAN);
                if (chunks.isEmpty() && strings.isEmpty()) words(chunk); else chunks.add(chunk);
                at += size;
            }
        }

        private void words(ByteBuffer c) {
            int count = c.getInt(8), start = c.getInt(20);
            boolean utf8 = (c.getInt(16) & 0x100) != 0;
            for (int i = 0; i < count; i++) {
                int p = start + c.getInt(28 + 4 * i), n;
                if (utf8) {
                    p += (c.get(p) & 0x80) != 0 ? 2 : 1;
                    n = c.get(p++) & 0xff;
                    if ((n & 0x80) != 0) n = (n & 0x7f) << 8 | c.get(p++) & 0xff;
                } else {
                    n = 2 * (c.getShort(p) & 0xffff);
                    p += 2;
                }
                strings.add(new String(c.array(), p, n, utf8 ? StandardCharsets.UTF_8 : StandardCharsets.UTF_16LE));
            }
        }

        private String text(int i) { return i < 0 ? "" : strings.get(i); }
        private String name(ByteBuffer c) { return text(c.getInt(20)); }

        /** Where the value of an attribute is, or -1. */
        private int find(ByteBuffer c, String attribute) {
            int start = 16 + c.getShort(24), size = c.getShort(26), count = c.getShort(28);
            for (int i = 0; i < count; i++) if (text(c.getInt(start + i * size + 4)).equals(attribute)) return start + i * size + 16;
            return -1;
        }

        private void number(String element, String attribute, int value) throws IOException {
            for (ByteBuffer c : chunks) if (c.getShort(0) == START && name(c).equals(element)) {
                int at = find(c, attribute);
                if (at >= 0) { c.putInt(at, value); return; }
            }
            throw new IOException("The app template has no " + attribute);
        }

        byte[] fill(String pkg, String label, String version, Set<String> allowed, int turn) throws IOException {
            Set<String> optional = new HashSet<>();
            for (List<String> l : PERMISSIONS.values()) for (String s : l) optional.add("android.permission." + s);
            for (int i = 0; i < chunks.size(); i++) {
                ByteBuffer c = chunks.get(i);
                if (c.getShort(0) != START || !name(c).equals("uses-permission")) continue;
                String p = text(c.getInt(find(c, "name")));
                if (optional.contains(p) && !allowed.contains(p)) {
                    chunks.remove(i); // this element has nothing inside, so its end comes right after it
                    chunks.remove(i--);
                }
            }
            for (int i = 0; i < strings.size(); i++) switch (strings.get(i)) {
                case "app.omnihub.template": strings.set(i, pkg); break;
                case "TEMPLATE_LABEL": strings.set(i, label); break;
                case "TEMPLATE_VERSION": strings.set(i, version); break;
                default:
            }
            number("manifest", "versionCode", (int) (System.currentTimeMillis() / 60000));
            number("activity", "screenOrientation", turn);
            ByteArrayOutputStream body = new ByteArrayOutputStream();
            ByteBuffer offsets = little(4 * strings.size());
            for (String s : strings) {
                offsets.putInt(body.size());
                byte[] raw = s.getBytes(StandardCharsets.UTF_16LE);
                body.write(little(2).putShort((short) (raw.length / 2)).array(), 0, 2);
                body.write(raw, 0, raw.length);
                body.write(0);
                body.write(0);
            }
            while (body.size() % 4 != 0) body.write(0);
            int start = 28 + 4 * strings.size();
            byte[] pool = join(little(28).putShort((short) 1).putShort((short) 28).putInt(start + body.size()).putInt(strings.size()).putInt(0).putInt(0).putInt(start).putInt(0).array(),
                offsets.array(), body.toByteArray());
            ByteArrayOutputStream rest = new ByteArrayOutputStream();
            for (ByteBuffer c : chunks) rest.write(c.array(), 0, c.capacity());
            return join(little(8).putShort((short) 3).putShort((short) 8).putInt(8 + pool.length + rest.size()).array(), pool, rest.toByteArray());
        }
    }

    private Packer() {}
}
