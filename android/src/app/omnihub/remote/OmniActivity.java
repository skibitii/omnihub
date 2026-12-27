package app.omnihub.remote;

import android.Manifest;
import android.app.PendingIntent;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.AlarmClock;
import android.provider.MediaStore;
import android.provider.Settings;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.speech.RecognizerIntent;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import app.omnihub.shell.MainActivity;
import app.omnihub.shell.R;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** OmniHub on Android. The interface and the agents run in the web page; this gives them files, a key safe, the network and the app maker. */
public class OmniActivity extends MainActivity {
    private static OmniActivity shown;

    private final ExecutorService pool = Executors.newCachedThreadPool();
    private final Map<Integer, HttpURLConnection> open = new ConcurrentHashMap<>();
    private String secret;
    private boolean working;
    private View preview;
    private WebView previewWeb;
    private File waiting; // an app that installs once the person has allowed installing
    private String waitingName;
    private ServerSocket door; // open while somebody signs in with the browser
    private String ticket, way; // way: where the browser comes back to, if the sign-in page needs a fixed place
    private static final int SPEECH = 21;
    private int speaking; // the page's request for voice typing

    @Override protected String origin() { return "http://" + HOST; } // a PC on the home network has no certificate, and a secure page may not talk to it

    @Override
    protected void ready() {
        shown = this;
        byte[] r = new byte[24];
        new SecureRandom().nextBytes(r);
        secret = Base64.encodeToString(r, Base64.NO_WRAP | Base64.URL_SAFE);
        workspace().mkdirs();
        data().mkdirs();
        web.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
        web.addJavascriptInterface(new Bridge(), "OmniNative");
    }

    /** Only OmniHub's own page can read this, so nothing else in the web view can use the bridge. */
    @Override
    protected WebResourceResponse serve(Uri u) {
        if (!"/__key".equals(u.getPath())) return super.serve(u);
        return new WebResourceResponse("text/plain", "utf-8", new ByteArrayInputStream(secret.getBytes(StandardCharsets.US_ASCII)));
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (code != SPEECH) return;
        java.util.ArrayList<String> said = result == RESULT_OK && data != null ? data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS) : null;
        reply(speaking, "done", said == null || said.isEmpty() ? "" : said.get(0));
    }

    @Override protected boolean busy() { return working || Helper.on != null; } // the bar on top of other apps talks to this page
    @Override protected void onDestroy() { if (shown == this) shown = null; if (ear != null) ear.stop(); Mouth.hush(); work(false); super.onDestroy(); }
    @Override protected void onStart() { super.onStart(); Updated.plan(this, false); }
    @Override protected void onStop() { super.onStop(); if (!busy() && !isChangingConfigurations()) Updated.plan(this, true); }
    /** Somebody looks at it, works with it, or talks to the bar. */
    static boolean inUse() { return Helper.on != null || shown != null && (shown.front || shown.busy()); }
    @Override protected void onPause() { front = false; cover(); super.onPause(); }
    @Override public void onConfigurationChanged(Configuration c) { super.onConfigurationChanged(c); tell("resume", new JSONObject()); }
    @Override protected void back() { if (preview != null) closePreview(); else super.back(); }

    private static boolean begun;
    @Override
    protected void onResume() {
        super.onResume();
        if (!begun) { begun = true; Updated.over(this); }
        front = true;
        cover();
        tell("resume", new JSONObject());
        if (waiting != null && getPackageManager().canRequestPackageInstalls()) {
            File f = waiting;
            waiting = null;
            pool.execute(() -> { try { install(f, waitingName); } catch (Exception e) { failed(waitingName, e); } });
        }
    }

    // the bar on top of other apps -------------------------------------------------
    private boolean front;
    private Ear ear;
    private static JSONObject later; // what was said to the bar while OmniHub was closed

    /** True while OmniHub fills the screen. Beside other windows the bar stays. */
    static boolean covers() { OmniActivity a = shown; return a != null && a.front && !a.isInMultiWindowMode(); }
    private void cover() {
        Helper h = Helper.on;
        if (h != null) h.bar.cover(covers());
        try { tell("covered", new JSONObject().put("on", covers())); } catch (JSONException e) { throw new IllegalStateException(e); }
    }

    /** The person switched the helper on or off in Android's settings. */
    static void helper(boolean on) {
        OmniActivity a = shown;
        if (a == null) return;
        a.runOnUiThread(() -> { if (on || a.front) a.web.onResume(); else if (!a.busy()) a.web.onPause(); });
        try { a.tell("helper", new JSONObject().put("on", on)); } catch (JSONException e) { throw new IllegalStateException(e); }
    }

    /** Something the person did in the bar. When Android has closed OmniHub in the meantime, it starts again and hears about it then. */
    static void bar(String kind, String text) {
        try {
            JSONObject v = new JSONObject().put("kind", kind).put("text", text);
            OmniActivity a = shown;
            if (a != null) { a.tell("bar", v); return; }
            Helper h = Helper.on;
            if (h == null || !(kind.equals("say") || kind.equals("listen") || kind.equals("open") || kind.equals("close"))) return;
            if (kind.equals("open") || kind.equals("close")) h.bar.show(new JSONObject().put("mode", kind.equals("open") ? "open" : "bubble"));
            if (kind.equals("close")) return;
            later = v;
            h.startActivity(new Intent(h, OmniActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_NO_ANIMATION));
        } catch (JSONException e) { throw new IllegalStateException(e); }
    }

    private final class Hears implements Ear.Told {
        @Override public void heard(String kind, String text) { try { tell("ear", new JSONObject().put("kind", kind).put("text", text)); } catch (JSONException e) { throw new IllegalStateException(e); } }
        @Override public void level(float v) { Helper h = Helper.on; if (h != null) h.bar.level(v); }
    }

    /** Other apps open from the helper, because Android does not let an app in the background open them. */
    private void go(Intent i) throws IOException { go(i, ""); }
    /** side: "left", "right" or "full". Laptops put the window there. Phones and tablets open it next to the app in front. */
    private void go(Intent i, String side) throws IOException {
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        Helper h = Helper.on;
        android.os.Bundle where = null;
        if (!side.isEmpty()) {
            if (!side.equals("full")) i.addFlags(Intent.FLAG_ACTIVITY_LAUNCH_ADJACENT);
            android.graphics.Rect r = room();
            if (side.equals("left")) r.right = r.centerX(); else if (side.equals("right")) r.left = r.centerX();
            where = android.app.ActivityOptions.makeBasic().setLaunchBounds(r).toBundle();
        }
        try { if (h != null) h.startActivity(i, where); else startActivity(i, where); }
        catch (android.content.ActivityNotFoundException e) { throw new IOException("No app on this device can do that."); }
        catch (SecurityException e) { throw new IOException("Android does not allow that."); }
    }

    private int volume(JSONObject a) throws JSONException, IOException {
        AudioManager m = getSystemService(AudioManager.class);
        int most = m.getStreamMaxVolume(AudioManager.STREAM_MUSIC), now = m.getStreamVolume(AudioManager.STREAM_MUSIC);
        try {
            if (a.has("mute")) m.adjustStreamVolume(AudioManager.STREAM_MUSIC, a.getBoolean("mute") ? AudioManager.ADJUST_MUTE : AudioManager.ADJUST_UNMUTE, AudioManager.FLAG_SHOW_UI);
            else {
                int to = a.has("to") ? Math.round(a.getInt("to") * most / 100f) : now + (a.getInt("by") > 0 ? 1 : -1) * Math.max(1, Math.round(Math.abs(a.getInt("by")) * most / 100f));
                m.setStreamVolume(AudioManager.STREAM_MUSIC, Math.max(0, Math.min(most, to)), AudioManager.FLAG_SHOW_UI);
            }
        } catch (SecurityException e) { throw new IOException("Do not disturb is on, so Android does not let the volume change."); }
        return Math.round(100f * m.getStreamVolume(AudioManager.STREAM_MUSIC) / most);
    }

    private JSONArray apps() throws JSONException {
        JSONArray out = new JSONArray();
        PackageManager m = getPackageManager();
        for (android.content.pm.ResolveInfo r : m.queryIntentActivities(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0))
            if (!r.activityInfo.packageName.equals(getPackageName())) out.put(new JSONObject().put("name", String.valueOf(r.loadLabel(m))).put("package", r.activityInfo.packageName));
        return out;
    }

    private File workspace() { return new File(getFilesDir(), "ws"); }
    private File data() { return new File(getFilesDir(), "data"); }

    /** Paths belong to the workspace. Full paths work in the shared storage once the person has allowed that. */
    private File file(String path) throws IOException {
        File root = workspace(), f = path.startsWith("/") ? new File(path) : new File(root, path);
        String full = f.getCanonicalPath();
        if (full.equals(root.getCanonicalPath()) || full.startsWith(root.getCanonicalPath() + "/")) return f;
        String shared = Environment.getExternalStorageDirectory().getCanonicalPath();
        if (Build.VERSION.SDK_INT >= 30 && Environment.isExternalStorageManager() && (full.equals(shared) || full.startsWith(shared + "/"))) return f;
        throw new IOException(path + " is outside the workspace folder.");
    }

    private static String read(File f) throws IOException { try (InputStream in = new FileInputStream(f)) { return new String(Packer.all(in), StandardCharsets.UTF_8); } }
    private static byte[] bytes(InputStream in) throws IOException {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
        return out.toByteArray();
    }

    /** Written next to the old file and then swapped in, so a crash never leaves half a file. */
    private static void write(File f, byte[] data) throws IOException {
        File folder = f.getParentFile();
        if (folder != null) folder.mkdirs();
        File tmp = new File(f.getPath() + ".tmp~");
        try (FileOutputStream out = new FileOutputStream(tmp)) { out.write(data); out.getFD().sync(); }
        if (!tmp.renameTo(f)) throw new IOException("Could not save " + f.getName());
    }

    private static boolean wipe(File f) {
        File[] list = f.listFiles();
        if (list != null) for (File x : list) wipe(x);
        return f.delete();
    }

    // key safe ------------------------------------------------------------------
    private SecretKey vaultKey() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (!store.containsAlias("vault")) {
            KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
            g.init(new KeyGenParameterSpec.Builder("vault", KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
            g.generateKey();
        }
        return (SecretKey) store.getKey("vault", null);
    }

    private SharedPreferences vault() { return getSharedPreferences("vault", MODE_PRIVATE); }

    private void putSecret(String name, String value) throws Exception {
        if (value.isEmpty()) { vault().edit().remove(name).commit(); return; }
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, vaultKey());
        vault().edit().putString(name, Base64.encodeToString(c.getIV(), Base64.NO_WRAP) + ":" + Base64.encodeToString(c.doFinal(value.getBytes(StandardCharsets.UTF_8)), Base64.NO_WRAP)).commit();
    }

    private String getSecret(String name) throws Exception {
        String raw = vault().getString(name, null);
        if (raw == null) return "";
        String[] p = raw.split(":");
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, vaultKey(), new GCMParameterSpec(128, Base64.decode(p[0], Base64.NO_WRAP)));
        return new String(c.doFinal(Base64.decode(p[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
    }

    // talking to the page -------------------------------------------------------
    private void send(String js) { web.post(() -> web.evaluateJavascript(js, null)); }
    private void reply(int id, String kind, Object value) { send("window.__native&&__native(" + id + "," + JSONObject.quote(kind) + "," + (value instanceof String ? JSONObject.quote((String) value) : String.valueOf(value)) + ")"); }
    private void tell(String kind, JSONObject value) { send("window.__native&&__native(0," + JSONObject.quote(kind) + "," + value + ")"); }

    static void installed(String name, String pkg, int status, String message) {
        OmniActivity a = shown;
        if (a == null) return;
        try {
            a.tell("installed", new JSONObject().put("name", name).put("package", pkg).put("ok", status == PackageInstaller.STATUS_SUCCESS)
                .put("cancelled", status == PackageInstaller.STATUS_FAILURE_ABORTED).put("error", message));
        } catch (JSONException e) { throw new IllegalStateException(e); }
    }

    private void failed(String name, Exception e) { installed(name, "", PackageInstaller.STATUS_FAILURE, e.getMessage()); }

    final class Bridge {
        /** Quick things, answered at once. */
        @JavascriptInterface
        public String call(String key, String what, String json) {
            try {
                if (!secret.equals(key)) throw new IOException("Not allowed");
                return new JSONObject().put("ok", quick(what, new JSONObject(json))).toString();
            } catch (Exception e) {
                return "{\"error\":" + JSONObject.quote(e.getMessage() == null ? e.toString() : e.getMessage()) + "}";
            }
        }

        /** Slow things, answered through __native(id, ...). */
        @JavascriptInterface
        public void start(String key, int id, String what, String json) {
            if (!secret.equals(key)) return;
            pool.execute(() -> {
                try { slow(id, what, new JSONObject(json)); }
                catch (Exception e) { reply(id, "error", e.getMessage() == null ? e.toString() : e.getMessage()); }
            });
        }
    }

    private Object quick(String what, JSONObject a) throws Exception {
        switch (what) {
            case "list": {
                JSONArray out = new JSONArray();
                File[] list = file(a.getString("path")).listFiles();
                if (list == null) throw new IOException("There is no folder called " + a.getString("path"));
                Arrays.sort(list);
                for (File f : list) out.put(new JSONObject().put("name", f.getName()).put("dir", f.isDirectory()).put("size", f.length()));
                return out;
            }
            case "read": {
                File f = file(a.getString("path"));
                if (!f.isFile()) throw new IOException("There is no file called " + a.getString("path"));
                if (f.length() > 4_000_000) throw new IOException("This file is too large to read.");
                String s = read(f);
                if (s.lastIndexOf('\0', 8000) >= 0) throw new IOException("This is not a text file.");
                return s;
            }
            case "exists": return file(a.getString("path")).exists();
            case "write": write(file(a.getString("path")), a.getString("text").getBytes(StandardCharsets.UTF_8)); return true;
            case "bytes": write(file(a.getString("path")), Base64.decode(a.getString("data"), Base64.DEFAULT)); return true; // a finished app that came from one of their PCs
            case "delete": return wipe(file(a.getString("path")));
            case "load": { File f = new File(data(), name(a)); return f.isFile() ? read(f) : ""; }
            case "save": write(new File(data(), name(a)), a.getString("text").getBytes(StandardCharsets.UTF_8)); return true;
            case "drop": return new File(data(), name(a)).delete();
            case "secret": return getSecret(a.getString("name"));
            case "setSecret": putSecret(a.getString("name"), a.getString("value")); return true;
            case "cancel": { HttpURLConnection c = open.remove(a.getInt("id")); if (c != null) pool.execute(c::disconnect); return true; }
            case "signin": {
                if (door != null) door.close();
                door = new ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"));
                way = a.optString("path");
                byte[] r = new byte[24];
                new SecureRandom().nextBytes(r);
                ticket = Base64.encodeToString(r, Base64.NO_WRAP | Base64.NO_PADDING | Base64.URL_SAFE);
                return new JSONObject().put("port", door.getLocalPort()).put("ticket", ticket);
            }
            case "sha256": return Base64.encodeToString(MessageDigest.getInstance("SHA-256").digest(a.getString("text").getBytes(StandardCharsets.US_ASCII)), Base64.NO_WRAP | Base64.NO_PADDING | Base64.URL_SAFE);
            case "signed": { // is this really from whoever has the key?
                java.math.BigInteger n = new java.math.BigInteger(1, Base64.decode(a.getString("n"), Base64.URL_SAFE)), e = new java.math.BigInteger(1, Base64.decode(a.getString("e"), Base64.URL_SAFE));
                java.security.Signature s = java.security.Signature.getInstance("SHA256withRSA");
                s.initVerify(java.security.KeyFactory.getInstance("RSA").generatePublic(new java.security.spec.RSAPublicKeySpec(n, e)));
                s.update(a.getString("text").getBytes(StandardCharsets.US_ASCII));
                return n.bitLength() >= 2048 && s.verify(Base64.decode(a.getString("sig"), Base64.URL_SAFE));
            }
            case "browse":
                try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(a.getString("url")))); return true; }
                catch (android.content.ActivityNotFoundException e) { throw new IOException("This device has no web browser to sign in with."); }
            case "allowed": return allowed();
            case "allow": runOnUiThread(() -> allow(a.optString("what"))); return true;
            case "working": runOnUiThread(() -> work(a.optBoolean("on"))); return true;
            case "preview": { File f = file(a.getString("folder")); runOnUiThread(() -> openPreview(f, a.optString("name"), a.optString("apk"))); return true; }
            case "launch": {
                Intent i = getPackageManager().getLaunchIntentForPackage(a.getString("package"));
                if (i == null) throw new IOException("This app is not installed.");
                runOnUiThread(() -> startActivity(i));
                return true;
            }
            case "shared": return ear != null && ear.shared();
            case "headphones": return Mouth.headphones(this);
            case "speak": { String t = a.getString("text"); float r = (float) a.optDouble("rate", 1); runOnUiThread(() -> Mouth.speak(this, t, r)); return true; }
            case "hush": runOnUiThread(Mouth::hush); return true;
            case "bar": runOnUiThread(() -> { Helper h = Helper.on; if (h != null) try { h.bar.show(a); } catch (JSONException e) { throw new IllegalStateException(e); } }); return true;
            case "helper": { Helper h = Helper.on; return new JSONObject().put("on", h != null).put("mode", h == null ? "off" : h.bar.mode()).put("covered", covers()); }
            case "later": { // said while OmniHub was closed: it goes back out of the way and does it
                JSONObject v = later;
                later = null;
                if (v != null) runOnUiThread(() -> moveTaskToBack(true));
                return v == null ? JSONObject.NULL : v;
            }
            case "front": go(new Intent(this, OmniActivity.class)); return true;
            case "ear": {
                String how = a.getString("do");
                if (ear == null) ear = new Ear(this, new Hears());
                if (how.equals("start")) ear.start(); else if (how.equals("once")) ear.once(); else ear.stop();
                return true;
            }
            case "open_app": {
                Intent i = getPackageManager().getLaunchIntentForPackage(a.getString("package"));
                if (i == null) throw new IOException("This app cannot be opened.");
                go(i, a.optString("side"));
                return true;
            }
            case "open_url": {
                String u = a.getString("url");
                if (!u.matches("(?i)(https?://|mailto:|tel:|geo:|smsto:).+")) throw new IOException("Give a full address that starts with https://.");
                Intent page = (new Intent(u.regionMatches(true, 0, "smsto:", 0, 6) ? Intent.ACTION_SENDTO : u.regionMatches(true, 0, "tel:", 0, 4) ? Intent.ACTION_DIAL : Intent.ACTION_VIEW, Uri.parse(u)));
                go(page, a.optString("side"));
                return true;
            }
            case "page": { // one of Android's own settings pages
                String p = a.getString("action");
                if (!p.matches("(android\\.settings|android\\.intent\\.action\\.POWER_USAGE)[A-Z_.]+")) throw new IOException("Unknown page");
                go(new Intent(p));
                return true;
            }
            case "timer": go(new Intent(AlarmClock.ACTION_SET_TIMER).putExtra(AlarmClock.EXTRA_LENGTH, a.getInt("seconds")).putExtra(AlarmClock.EXTRA_MESSAGE, a.optString("label")).putExtra(AlarmClock.EXTRA_SKIP_UI, true)); return true;
            case "alarm": go(new Intent(AlarmClock.ACTION_SET_ALARM).putExtra(AlarmClock.EXTRA_HOUR, a.getInt("hour")).putExtra(AlarmClock.EXTRA_MINUTES, a.getInt("minute")).putExtra(AlarmClock.EXTRA_MESSAGE, a.optString("label")).putExtra(AlarmClock.EXTRA_SKIP_UI, true)); return true;
            case "timers": go(new Intent(AlarmClock.ACTION_SHOW_TIMERS)); return true;
            case "volume": return volume(a);
            case "media": {
                AudioManager m = getSystemService(AudioManager.class);
                for (int act : new int[] {KeyEvent.ACTION_DOWN, KeyEvent.ACTION_UP}) m.dispatchMediaKeyEvent(new KeyEvent(act, a.getInt("key")));
                return true;
            }
            case "torch": {
                CameraManager m = getSystemService(CameraManager.class);
                for (String id : m.getCameraIdList()) {
                    CameraCharacteristics c = m.getCameraCharacteristics(id);
                    if (Boolean.TRUE.equals(c.get(CameraCharacteristics.FLASH_INFO_AVAILABLE))) { m.setTorchMode(id, a.getBoolean("on")); return true; }
                }
                throw new IOException("This device has no flashlight.");
            }
            default: throw new IOException("Unknown request " + what);
        }
    }

    private static String name(JSONObject a) throws JSONException, IOException {
        String n = a.getString("name");
        if (!n.matches("[\\w-]+\\.json")) throw new IOException("Wrong name");
        return n;
    }

    private void slow(int id, String what, JSONObject a) throws Exception {
        switch (what) {
            case "http": http(id, a); break;
            case "derive": reply(id, "done", Locked.derive(a.getString("words"), a.getString("salt"), a.getInt("rounds"))); break;
            case "seal": reply(id, "done", Locked.seal(a.getString("key"), a.getString("text"), a.getString("about"))); break;
            case "unseal": reply(id, "done", Locked.unseal(a.getString("key"), a.getString("data"), a.getString("about"))); break;
            case "keep": { // a backup goes where the person finds it
                if (Build.VERSION.SDK_INT < 29) throw new IOException("Saving to Downloads needs Android 10 or later.");
                ContentValues v = new ContentValues();
                v.put(MediaStore.MediaColumns.DISPLAY_NAME, a.getString("name"));
                v.put(MediaStore.MediaColumns.MIME_TYPE, "application/octet-stream");
                Uri u = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                try (OutputStream out = getContentResolver().openOutputStream(u)) { out.write(a.getString("text").getBytes(StandardCharsets.UTF_8)); }
                reply(id, "done", true);
                break;
            }
            case "apps": reply(id, "done", apps()); break;
            case "read_screen": reply(id, "done", Helper.need().read(a.optString("find"), a.optString("window"), a.optBoolean("text"))); break;
            case "scroll": Helper.need().scroll(!a.optString("way").equals("up")); reply(id, "done", true); break;
            case "at": reply(id, "done", Helper.need().at(a)); break;
            case "use": Helper.need().use(a.getInt("id"), a.getString("do"), a.optString("text")); reply(id, "done", true); break;
            case "touch": Helper.need().touch(a); reply(id, "done", true); break;
            case "sleep": Thread.sleep(Math.max(0, Math.min(10000, a.optInt("ms")))); reply(id, "done", true); break;
            case "placed": reply(id, "done", Helper.need().placed()); break;
            case "settle": Helper.need().settle(); reply(id, "done", true); break;
            case "shot": reply(id, "done", Helper.need().shot(a.optInt("edge", 1280))); break;
            case "point": Helper.need().point(a); reply(id, "done", true); break;
            case "signedIn": reply(id, "done", signedIn(door, ticket, way)); break;
            case "dictate": runOnUiThread(() -> {
                speaking = id;
                try { startActivityForResult(new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM), SPEECH); }
                catch (android.content.ActivityNotFoundException e) { reply(id, "error", "This device has no voice typing of its own. Use the microphone on your keyboard."); }
            }); break;
            case "pack": {
                File target = file(a.getString("target"));
                reply(id, "done", Packer.build(this, file(a.getString("folder")), a.optString("icon").isEmpty() ? null : file(a.getString("icon")), a, target));
                break;
            }
            case "packWindows": reply(id, "done", Packer.windows(this, file(a.getString("folder")), a.optString("icon").isEmpty() ? null : file(a.getString("icon")), a, file(a.getString("target")))); break;
            case "packSite": reply(id, "done", Packer.site(file(a.getString("folder")), file(a.getString("target")))); break;
            case "install": install(file(a.getString("path")), a.getString("name")); reply(id, "done", new JSONObject()); break;
            case "installFrom": { // made on a paired PC
                HttpURLConnection c = (HttpURLConnection) new URL(a.getString("url")).openConnection();
                if (c.getResponseCode() != 200) throw new IOException("The PC did not send the app.");
                File f = new File(getCacheDir(), "from-pc.apk");
                try (InputStream in = c.getInputStream()) { write(f, bytes(in)); }
                install(f, a.getString("name"));
                reply(id, "done", new JSONObject());
                break;
            }
            case "updateLater": { // fetched now, and put in place once the person has left OmniHub (Updated.java)
                File f = Updated.file(OmniActivity.this);
                f.delete();
                if (!a.optString("url").isEmpty()) { File part = new File(getCacheDir(), "later.part"); fetch(a.getString("url"), part); if (!part.renameTo(f)) throw new IOException("The update could not be saved."); }
                reply(id, "done", new JSONObject().put("alone", Updated.can(OmniActivity.this)).put("helper", Helper.on != null));
                break;
            }
            case "update": { // a newer OmniHub from its own releases page
                File f = new File(getCacheDir(), "update.apk");
                fetch(a.getString("url"), f);
                android.content.pm.PackageInfo now = getPackageManager().getPackageInfo(getPackageName(), 0), next = getPackageManager().getPackageArchiveInfo(f.getPath(), 0);
                if (next == null || !getPackageName().equals(next.packageName) || number(next) <= number(now)) throw new IOException("The download is not a newer OmniHub.");
                send("window.__native&&__native(0,\"update\",1)");
                Thread.sleep(400); // the page draws "Installing" before Android's question covers it
                Updated.begins(this);
                install(f, "OmniHub"); // Android itself refuses it when it was not signed with the same key
                reply(id, "done", new JSONObject());
                break;
            }
            case "download": {
                if (Build.VERSION.SDK_INT < 29) throw new IOException("Saving to Downloads needs Android 10 or later.");
                File f = file(a.getString("path"));
                ContentValues v = new ContentValues();
                v.put(MediaStore.MediaColumns.DISPLAY_NAME, f.getName());
                v.put(MediaStore.MediaColumns.MIME_TYPE, f.getName().endsWith(".apk") ? "application/vnd.android.package-archive" : f.getName().endsWith(".zip") ? "application/zip" : "application/octet-stream");
                Uri u = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                try (OutputStream out = getContentResolver().openOutputStream(u); InputStream in = new FileInputStream(f)) { out.write(bytes(in)); }
                reply(id, "done", new JSONObject());
                break;
            }
            case "try": runOnUiThread(() -> { try { tryApp(id, file(a.getString("folder")), a.optInt("width", 412), a.optInt("height", 915), a.optString("watch")); } catch (Exception e) { reply(id, "error", e.getMessage()); } }); break;
            default: throw new IOException("Unknown request " + what);
        }
    }

    @SuppressWarnings("deprecation")
    private static long number(android.content.pm.PackageInfo i) { return Build.VERSION.SDK_INT >= 28 ? i.getLongVersionCode() : i.versionCode; }

    /** Follows GitHub to where it keeps its files, and nowhere else. */
    private void fetch(String url, File target) throws IOException {
        for (int hop = 0; hop < 6; hop++) {
            URL u = new URL(url);
            if (!u.getProtocol().equals("https") || !(u.getHost().equals("github.com") || u.getHost().endsWith(".githubusercontent.com"))) throw new IOException("The update is not where it should be.");
            HttpURLConnection c = (HttpURLConnection) u.openConnection();
            c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(20000);
            c.setReadTimeout(60000);
            int status = c.getResponseCode();
            if (status >= 300 && status < 400) { url = new URL(u, c.getHeaderField("Location")).toString(); c.disconnect(); continue; }
            if (status != 200) throw new IOException("The update could not be downloaded (error " + status + ").");
            long all = c.getContentLengthLong(), had = 0, told = 0;
            try (InputStream in = c.getInputStream(); FileOutputStream out = new FileOutputStream(target)) {
                byte[] buf = new byte[65536];
                for (int n; (n = in.read(buf)) > 0; ) {
                    out.write(buf, 0, n);
                    had += n;
                    if (all > 0 && had - told > all / 100) { told = had; send("window.__native&&__native(0,\"update\"," + Math.min(0.99, had / (double) all) + ")"); }
                }
            }
            if (all > 0 && had != all) throw new IOException("The download was cut off. Try it again.");
            return;
        }
        throw new IOException("The update could not be downloaded.");
    }

    /** Waits until the browser comes back from the sign-in page, and returns the code it brings. */
    private String signedIn(ServerSocket at, String ticket, String way) throws IOException {
        long end = System.currentTimeMillis() + 15 * 60_000;
        try {
            while (true) {
                int left = (int) (end - System.currentTimeMillis());
                if (left <= 0) throw new SocketTimeoutException();
                at.setSoTimeout(left);
                try (Socket s = at.accept()) {
                    s.setSoTimeout(5000);
                    byte[] buf = new byte[8192];
                    int n = s.getInputStream().read(buf);
                    String[] first = new String(buf, 0, Math.max(n, 0), StandardCharsets.US_ASCII).split("\r\n", 2)[0].split(" ");
                    Uri u = Uri.parse("http://localhost" + (first.length > 1 ? first[1] : "/"));
                    boolean ours = first[0].equals("GET") && (way.isEmpty() ? ("/" + ticket).equals(u.getPath()) : way.equals(u.getPath()) && ticket.equals(u.getQueryParameter("state")));
                    String code = ours ? u.getQueryParameter("code") : null;
                    byte[] page = (!ours ? "Not found" : "<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>OmniHub</title>"
                        + "<style>body{margin:0;min-height:100vh;display:grid;place-content:center;padding:28px;background:#18191c;color:#ededf0;font:17px/1.5 system-ui}h1{font-size:30px;margin:0 0 8px}p{margin:0 0 28px;color:#a5a7af}"
                        + "a{background:#7db1ff;color:#18191c;text-decoration:none;font-weight:600;border-radius:12px;padding:14px 22px;justify-self:start}</style>"
                        + (code == null ? "<h1>That did not work</h1><p>No sign-in came back. Start it again in OmniHub.</p>" : "<h1>You are signed in</h1><p>OmniHub is ready to use.</p>")
                        + "<a href='omnihub://open'>Back to OmniHub</a>" + (code == null ? "" : "<script>location.href='omnihub://open'</script>")).getBytes(StandardCharsets.UTF_8);
                    OutputStream out = s.getOutputStream();
                    out.write(("HTTP/1.1 " + (ours ? "200 OK" : "404 Not Found") + "\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\nContent-Length: " + page.length + "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                    out.write(page);
                    out.flush();
                    if (ours && code == null) throw new IllegalStateException("The sign-in was cancelled.");
                    if (ours) return way.isEmpty() ? code : u.getEncodedQuery();
                } catch (SocketTimeoutException e) {
                    if (System.currentTimeMillis() >= end) throw e;
                }
            }
        } catch (SocketTimeoutException e) {
            throw new IOException("The sign-in took too long. Start it again.");
        } catch (java.net.SocketException e) {
            throw new IOException("replaced"); // a newer sign-in was started
        } finally {
            at.close();
        }
    }

    /** The screen without the bars of Android. */
    private android.graphics.Rect room() {
        android.view.WindowManager m = getSystemService(android.view.WindowManager.class);
        if (Build.VERSION.SDK_INT < 30) { android.graphics.Point p = new android.graphics.Point(); m.getDefaultDisplay().getSize(p); return new android.graphics.Rect(0, 0, p.x, p.y); }
        android.view.WindowMetrics w = m.getMaximumWindowMetrics();
        android.graphics.Insets s = w.getWindowInsets().getInsetsIgnoringVisibility(android.view.WindowInsets.Type.systemBars());
        android.graphics.Rect r = new android.graphics.Rect(w.getBounds());
        r.set(r.left + s.left, r.top + s.top, r.right - s.right, r.bottom - s.bottom);
        return r;
    }

    /** Looking something up must never reach the router or another device at home. */
    private static void onlyOpen(URL u) throws IOException {
        if (!u.getProtocol().matches("https?")) throw new IOException("Only web pages can be read.");
        for (java.net.InetAddress x : java.net.InetAddress.getAllByName(u.getHost())) {
            byte[] b = x.getAddress();
            boolean home = b.length == 4 ? (b[0] == 100 && (b[1] & 0xC0) == 64) || b[0] == 0 : (b[0] & 0xFE) == 0xFC;
            if (home || x.isAnyLocalAddress() || x.isLoopbackAddress() || x.isLinkLocalAddress() || x.isSiteLocalAddress() || x.isMulticastAddress()) throw new IOException("This address is not on the open web.");
        }
    }
    private void http(int id, JSONObject a) throws Exception {
        if (a.optBoolean("open")) onlyOpen(new URL(a.getString("url")));
        HttpURLConnection c = (HttpURLConnection) new URL(a.getString("url")).openConnection();
        open.put(id, c);
        try {
            c.setInstanceFollowRedirects(false); // a key must never travel on to another address
            c.setConnectTimeout(20000);
            c.setReadTimeout(a.optInt("timeout", 600000));
            c.setRequestMethod(a.getString("method"));
            JSONObject h = a.getJSONObject("headers");
            for (Iterator<String> i = h.keys(); i.hasNext(); ) { String k = i.next(); c.setRequestProperty(k, h.getString(k)); }
            if (!a.isNull("body")) {
                byte[] body = a.getString("body").getBytes(StandardCharsets.UTF_8);
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(body.length);
                try (OutputStream out = c.getOutputStream()) { out.write(body); }
            }
            int status = c.getResponseCode();
            JSONObject headers = new JSONObject();
            for (Map.Entry<String, List<String>> e : c.getHeaderFields().entrySet()) if (e.getKey() != null) headers.put(e.getKey(), e.getValue().get(0));
            reply(id, "head", new JSONObject().put("status", status).put("headers", headers));
            InputStream in = status >= 400 ? c.getErrorStream() : c.getInputStream();
            if (in != null) {
                byte[] buf = new byte[32768];
                for (int n; (n = in.read(buf)) > 0; ) reply(id, "data", Base64.encodeToString(buf, 0, n, Base64.NO_WRAP));
                in.close();
            }
            reply(id, "done", new JSONObject());
        } finally {
            open.remove(id);
            c.disconnect();
        }
    }

    // permissions -----------------------------------------------------------------
    private JSONObject allowed() throws JSONException {
        boolean laptop = getPackageManager().hasSystemFeature("org.chromium.arc") || getPackageManager().hasSystemFeature(PackageManager.FEATURE_PC);
        return new JSONObject().put("install", getPackageManager().canRequestPackageInstalls())
            .put("files", Build.VERSION.SDK_INT >= 30 ? Environment.isExternalStorageManager() : JSONObject.NULL)
            .put("notify", Build.VERSION.SDK_INT < 33 || checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED)
            .put("storage", Environment.getExternalStorageDirectory().getPath()).put("version", Build.VERSION.RELEASE).put("model", Build.MODEL)
            .put("helper", Helper.on != null).put("mic", checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED)
            .put("hears", Ear.can(this)).put("local", Ear.local(this)).put("sees", Build.VERSION.SDK_INT >= 30)
            .put("laptop", laptop).put("form", laptop ? "laptop" : getResources().getConfiguration().smallestScreenWidthDp >= 600 ? "tablet" : "phone");
    }

    private void allow(String what) {
        Uri me = Uri.parse("package:" + getPackageName());
        if (what.equals("install")) startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, me));
        if (what.equals("files") && Build.VERSION.SDK_INT >= 30) startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, me));
        if (what.equals("notify") && Build.VERSION.SDK_INT >= 33) requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 9);
        if (what.equals("app")) startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, me));
        if (what.equals("mic")) {
            SharedPreferences p = getSharedPreferences("asked", MODE_PRIVATE);
            // After two refusals Android does not ask any more, and only its settings page is left
            if (p.getBoolean("mic", false) && !shouldShowRequestPermissionRationale(Manifest.permission.RECORD_AUDIO)) allow("app");
            else requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 10);
            p.edit().putBoolean("mic", true).apply();
        }
        if (what.equals("helper")) {
            String helper = new android.content.ComponentName(this, Helper.class).flattenToString(); // many devices then scroll to it and mark it
            android.os.Bundle b = new android.os.Bundle();
            b.putString(":settings:fragment_args_key", helper);
            startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).putExtra(":settings:fragment_args_key", helper).putExtra(":settings:show_fragment_args", b));
        }
    }

    private void work(boolean on) {
        if (on == working) return;
        working = on;
        Intent i = new Intent(this, WorkService.class);
        if (on) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            try { startForegroundService(i); } catch (IllegalStateException e) { /* started from the background: goes on without it */ }
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            stopService(i);
        }
    }

    // installing --------------------------------------------------------------------
    private void install(File apk, String name) throws IOException {
        if (!getPackageManager().canRequestPackageInstalls()) {
            waiting = apk;
            waitingName = name;
            runOnUiThread(() -> allow("install"));
            return;
        }
        put(this, apk, name, false);
    }
    /** `quiet`: nobody is looking, so nothing may appear. If Android wants to ask, it is left for the Update button. */
    static void put(Context c, File apk, String name, boolean quiet) throws IOException {
        PackageInstaller installer = c.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams p = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        if (Build.VERSION.SDK_INT >= 31) p.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED); // updates of apps made here need no second yes
        int id = installer.createSession(p);
        try (PackageInstaller.Session s = installer.openSession(id)) {
            try (OutputStream out = s.openWrite("app", 0, apk.length()); InputStream in = new FileInputStream(apk)) {
                byte[] buf = new byte[65536];
                for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
                s.fsync(out);
            }
            Intent i = new Intent(c, InstallResult.class).putExtra("app", name).putExtra("quiet", quiet);
            s.commit(PendingIntent.getBroadcast(c, id, i, PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0)).getIntentSender());
        }
    }

    // trying apps ---------------------------------------------------------------------
    private static WebViewClient folder(File folder, String host, String head) {
        return new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return !host.equals(r.getUrl().getHost()); }
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if (!host.equals(u.getHost())) return null;
                return page(u, path -> {
                    File f = new File(folder, path);
                    if (!f.getCanonicalPath().startsWith(folder.getCanonicalPath() + "/")) throw new IOException("outside");
                    if (head.isEmpty() || !path.equals("/index.html")) return new FileInputStream(f);
                    String s = read(f);
                    java.util.regex.Matcher m = java.util.regex.Pattern.compile("(?i)<head[^>]*>").matcher(s);
                    s = m.find() ? s.substring(0, m.end()) + head + s.substring(m.end()) : head + s;
                    return new ByteArrayInputStream(s.getBytes(StandardCharsets.UTF_8));
                });
            }
        };
    }

    /** A screen that nobody sees. Android draws nothing for an app in the background, and that is where people leave OmniHub while an app is being made. */
    private static class Stage {
        android.hardware.display.VirtualDisplay screen; android.app.Presentation window; android.media.ImageReader reader; android.media.Image last;
        Stage(android.app.Activity a, int wide, int high) {
            reader = android.media.ImageReader.newInstance(wide, high, android.graphics.PixelFormat.RGBA_8888, 3);
            reader.setOnImageAvailableListener(r -> {
                android.media.Image now = r.acquireLatestImage();
                if (now == null) return;
                if (last != null) last.close();
                last = now;
            }, new android.os.Handler(a.getMainLooper()));
            screen = a.getSystemService(android.hardware.display.DisplayManager.class).createVirtualDisplay("OmniHub preview", wide, high, a.getResources().getDisplayMetrics().densityDpi, reader.getSurface(),
                android.hardware.display.DisplayManager.VIRTUAL_DISPLAY_FLAG_PRESENTATION | android.hardware.display.DisplayManager.VIRTUAL_DISPLAY_FLAG_OWN_CONTENT_ONLY);
            window = new android.app.Presentation(a, screen.getDisplay());
            window.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE);
        }
        Bitmap picture(int width, int height) {
            if (last == null) return null;
            android.media.Image.Plane p = last.getPlanes()[0];
            Bitmap all = Bitmap.createBitmap(p.getRowStride() / p.getPixelStride(), last.getHeight(), Bitmap.Config.ARGB_8888);
            all.copyPixelsFromBuffer(p.getBuffer());
            return Bitmap.createScaledBitmap(Bitmap.createBitmap(all, 0, 0, last.getWidth(), last.getHeight()), width, height, true);
        }
        void close() {
            try { if (window != null) window.dismiss(); } catch (RuntimeException e) { /* it is gone already */ }
            if (screen != null) screen.release();
            if (last != null) last.close();
            reader.close();
        }
    }

    /** Opens the app on a screen of its own, waits for its own report, and takes a picture. */
    private void tryApp(int id, File folder, int width, int height, String watch) throws IOException {
        if (!new File(folder, "index.html").isFile()) throw new IOException("That folder has no index.html.");
        float d = getResources().getDisplayMetrics().density;
        int wide = Math.round(width * d), high = Math.round(height * d);
        Stage made = null;
        WebView w = null;
        try {
            made = new Stage(this, wide, high);
            w = new WebView(made.window.getContext());
            made.window.setContentView(w, new FrameLayout.LayoutParams(-1, -1));
            made.window.show();
        } catch (RuntimeException e) { // without such a screen it opens behind the visible page
            if (made != null) made.close();
            made = null;
            w = new WebView(this);
            root.addView(w, 0, new FrameLayout.LayoutParams(wide, high));
            lay(w, wide, high);
        }
        Stage stage = made;
        WebView page = w;
        settings(page);
        page.setBackgroundColor(0xFFFFFFFF);
        page.setWebViewClient(folder(folder, "try.local", watch));
        page.loadUrl("https://try.local/index.html");
        long end = System.currentTimeMillis() + 15000;
        root.postDelayed(new Runnable() {
            @Override
            public void run() {
                page.evaluateJavascript("JSON.stringify(window.__report||null)", raw -> {
                    boolean ready = raw != null && !raw.equals("\"null\"") && !raw.equals("null");
                    if (!ready && System.currentTimeMillis() < end) { root.postDelayed(this, 250); return; }
                    try {
                        Bitmap b = stage == null ? null : stage.picture(width, height);
                        if (b == null) {
                            b = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
                            Canvas c = new Canvas(b);
                            c.scale(1 / d, 1 / d);
                            page.draw(c);
                        }
                        String report = ready ? new JSONArray("[" + raw + "]").getString(0) : "null";
                        reply(id, "done", new JSONObject().put("report", report).put("png", Base64.encodeToString(Packer.png(b), Base64.NO_WRAP)));
                    } catch (JSONException | RuntimeException e) {
                        reply(id, "error", String.valueOf(e.getMessage()));
                    }
                    if (stage == null) root.removeView(page); else stage.close();
                    page.destroy();
                });
            }
        }, 700);
    }

    /** Android gives nothing a size while OmniHub is in the background, which is where people leave it when they wait for an app. */
    private static void lay(View v, int wide, int high) {
        if (v.getWidth() == wide && v.getHeight() == high) return;
        v.measure(View.MeasureSpec.makeMeasureSpec(wide, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(high, View.MeasureSpec.EXACTLY));
        v.layout(0, 0, wide, high);
    }

    private void openPreview(File folder, String name, String apk) {
        closePreview();
        float d = getResources().getDisplayMetrics().density;
        LinearLayout all = new LinearLayout(this), bar = new LinearLayout(this);
        all.setOrientation(LinearLayout.VERTICAL);
        all.setBackgroundColor(getColor(R.color.back));
        bar.setGravity(Gravity.CENTER_VERTICAL);
        int gap = Math.round(8 * d);
        bar.setPadding(gap, gap / 2, gap, gap / 2);
        TextView title = new TextView(this);
        title.setText(name);
        title.setTextColor(0xFFEDEDF0);
        title.setTextSize(16);
        title.setSingleLine(true);
        title.setPadding(gap, 0, gap, 0);
        bar.addView(button("Back", 0xFF2C2E34, 0xFFEDEDF0, v -> closePreview()));
        bar.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        if (!apk.isEmpty()) bar.addView(button("Install", 0xFF7DB1FF, 0xFF18191C, v -> {
            closePreview();
            pool.execute(() -> { try { install(file(apk), name); } catch (Exception e) { failed(name, e); } });
        }));
        previewWeb = new WebView(this);
        settings(previewWeb);
        previewWeb.setWebViewClient(folder(folder, "preview.local", ""));
        all.addView(bar, new LinearLayout.LayoutParams(-1, -2));
        all.addView(previewWeb, new LinearLayout.LayoutParams(-1, 0, 1));
        root.addView(preview = all, new FrameLayout.LayoutParams(-1, -1));
        previewWeb.loadUrl("https://preview.local/index.html");
        previewWeb.requestFocus();
    }

    private Button button(String text, int back, int ink, View.OnClickListener on) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextColor(ink);
        b.setBackgroundTintList(android.content.res.ColorStateList.valueOf(back));
        b.setOnClickListener(on);
        return b;
    }

    private void closePreview() {
        if (preview == null) return;
        root.removeView(preview);
        previewWeb.destroy();
        preview = null;
        previewWeb = null;
    }
}
