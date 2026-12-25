package app.omnihub.shell;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.GeolocationPermissions;
import android.webkit.MimeTypeMap;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Shows the web app in assets/www as a full-screen Android app. It uses nothing but the Android framework. */
public class MainActivity extends Activity {
    protected static final String HOST = "app.local";
    private static final int PICK = 1, ALLOW = 2, LOCATE = 3;

    protected WebView web;
    protected FrameLayout root;
    private ValueCallback<Uri[]> picked;
    private PermissionRequest asked;
    private GeolocationPermissions.Callback where;
    private String whereFor;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.back));
        root = new FrameLayout(this);
        root.setBackgroundColor(getColor(R.color.back));
        root.addView(web);
        root.setOnApplyWindowInsetsListener((v, in) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            }
            v.setPadding(in.getSystemWindowInsetLeft(), in.getSystemWindowInsetTop(), in.getSystemWindowInsetRight(), in.getSystemWindowInsetBottom());
            return in.consumeSystemWindowInsets();
        });
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        else root.setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        setContentView(root);

        settings(web);
        web.setWebViewClient(new Pages());
        web.setWebChromeClient(new Chrome());
        web.setDownloadListener((url, agent, disposition, type, length) -> outside(Uri.parse(url)));
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0, this::back);
        }
        ready();
        if (state == null || web.restoreState(state) == null) web.loadUrl(start(getIntent()));
    }

    /** For subclasses: runs before the first page loads. */
    protected void ready() {}

    /** The address of the app's own pages. A secure page, so that camera, location and the like work. */
    protected String origin() { return "https://" + HOST; }

    protected static void settings(WebView web) {
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setSupportMultipleWindows(true); // window.open and target=_blank go to the browser
    }

    private String start(Intent intent) {
        String page = origin() + "/index.html";
        Uri u = intent == null ? null : intent.getData();
        // omnihub://pair?pair=TOKEN&url=ADDRESS connects this phone to a PC
        return u != null && "omnihub".equals(u.getScheme()) && u.getEncodedQuery() != null ? page + "#" + u.getEncodedQuery() : page;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (intent.getData() != null && intent.getData().getEncodedQuery() != null) { // omnihub://open only brings the app to the front
            web.loadUrl("about:blank"); // a change after the # alone would not reload the app
            web.loadUrl(start(intent));
            web.clearHistory();
        }
    }

    @Override protected void onSaveInstanceState(Bundle out) { super.onSaveInstanceState(out); web.saveState(out); }
    /** True while something must go on in the background. */
    protected boolean busy() { return false; }

    @Override protected void onPause() { super.onPause(); if (!busy()) web.onPause(); }
    @Override protected void onResume() { super.onResume(); web.onResume(); }
    @Override protected void onDestroy() { web.destroy(); super.onDestroy(); }
    @Override public void onBackPressed() { back(); }

    protected void back() {
        if (web.canGoBack()) web.goBack();
        else moveTaskToBack(true);
    }

    protected void outside(Uri u) {
        String scheme = u.getScheme();
        if (scheme == null || scheme.equals("file") || scheme.equals("content") || scheme.equals("javascript") || scheme.equals("intent")) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u));
        } catch (ActivityNotFoundException e) {
            // Nothing on this device opens such a link.
        }
    }

    private boolean may(String permission) { return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED; }

    protected class Pages extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
            if (HOST.equals(r.getUrl().getHost()) || !r.isForMainFrame()) return false;
            outside(r.getUrl());
            return true;
        }

        @Override
        public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
            Uri u = r.getUrl();
            return HOST.equals(u.getHost()) ? serve(u) : null;
        }
    }

    protected interface Files { InputStream open(String path) throws IOException; }

    protected WebResourceResponse serve(Uri u) { return page(u, path -> getAssets().open("www" + path, AssetManager.ACCESS_STREAMING)); }

    protected static WebResourceResponse page(Uri u, Files files) {
            String path = u.getPath() == null || u.getPath().endsWith("/") ? u.getPath() + "index.html" : u.getPath();
            Map<String, String> headers = new HashMap<>();
            headers.put("Cache-Control", "no-cache");
            headers.put("Access-Control-Allow-Origin", "*");
            try {
                InputStream in = files.open(path);
                String type = type(path);
                boolean text = type.startsWith("text/") || type.endsWith("json") || type.endsWith("svg+xml");
                return new WebResourceResponse(type, text ? "utf-8" : null, 200, "OK", headers, in);
            } catch (IOException e) {
                return new WebResourceResponse("text/plain", "utf-8", 404, "Not found", headers, new ByteArrayInputStream(new byte[0]));
            }
    }

    protected static String type(String path) {
            String end = path.substring(path.lastIndexOf('.') + 1).toLowerCase();
            switch (end) { // Android does not know all of these on every version
                case "html": return "text/html";
                case "js": case "mjs": return "text/javascript";
                case "css": return "text/css";
                case "json": case "webmanifest": return "application/json";
                case "svg": return "image/svg+xml";
                case "wasm": return "application/wasm";
                case "woff2": return "font/woff2";
                default:
                    String found = MimeTypeMap.getSingleton().getMimeTypeFromExtension(end);
                    return found == null ? "application/octet-stream" : found;
            }
        }

    protected class Chrome extends WebChromeClient {
        @Override
        public boolean onCreateWindow(WebView v, boolean dialog, boolean byUser, android.os.Message result) {
            if (!byUser) return false;
            WebView next = new WebView(MainActivity.this); // exists only to learn the address
            next.setWebViewClient(new WebViewClient() {
                @Override
                public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest r) {
                    outside(r.getUrl());
                    w.post(w::destroy);
                    return true;
                }
            });
            ((WebView.WebViewTransport) result.obj).setWebView(next);
            result.sendToTarget();
            return true;
        }

        @Override
        public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> done, FileChooserParams p) {
            if (picked != null) picked.onReceiveValue(null);
            picked = done;
            try {
                startActivityForResult(p.createIntent(), PICK);
            } catch (ActivityNotFoundException e) {
                picked = null;
                return false;
            }
            return true;
        }

        @Override
        public void onPermissionRequest(PermissionRequest r) {
            List<String> need = new ArrayList<>();
            for (String x : r.getResources()) {
                if (x.equals(PermissionRequest.RESOURCE_VIDEO_CAPTURE)) need.add(Manifest.permission.CAMERA);
                if (x.equals(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) need.add(Manifest.permission.RECORD_AUDIO);
            }
            if (!HOST.equals(r.getOrigin().getHost()) || need.isEmpty()) { r.deny(); return; }
            need.removeIf(MainActivity.this::may);
            if (need.isEmpty()) { r.grant(r.getResources()); return; }
            asked = r;
            requestPermissions(need.toArray(new String[0]), ALLOW);
        }

        @Override
        public void onGeolocationPermissionsShowPrompt(String origin, GeolocationPermissions.Callback done) {
            if (may(Manifest.permission.ACCESS_COARSE_LOCATION)) { done.invoke(origin, true, false); return; }
            where = done;
            whereFor = origin;
            requestPermissions(new String[] {Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, LOCATE);
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        super.onRequestPermissionsResult(code, names, results);
        if (code == ALLOW && asked != null) {
            boolean all = results.length > 0;
            for (int r : results) all &= r == PackageManager.PERMISSION_GRANTED;
            if (all) asked.grant(asked.getResources()); else asked.deny();
            asked = null;
        }
        if (code == LOCATE && where != null) {
            where.invoke(whereFor, may(Manifest.permission.ACCESS_COARSE_LOCATION), false);
            where = null;
        }
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (code != PICK || picked == null) return;
        Uri[] out = WebChromeClient.FileChooserParams.parseResult(result, data);
        if (data != null && data.getClipData() != null) { // several files at once
            out = new Uri[data.getClipData().getItemCount()];
            for (int i = 0; i < out.length; i++) out[i] = data.getClipData().getItemAt(i).getUri();
        }
        picked.onReceiveValue(out);
        picked = null;
    }
}
