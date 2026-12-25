package app.omnihub.remote;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Path;
import android.graphics.Point;
import android.graphics.Rect;
import android.hardware.HardwareBuffer;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputType;
import android.util.Base64;
import android.view.Display;
import android.view.KeyEvent;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;
import android.view.inputmethod.EditorInfo;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Omni Agent's eyes and hands on Android. The person turns it on once in Android's settings. It acts only when OmniHub's page asks for it. */
public class Helper extends AccessibilityService {
    static volatile Helper on;

    private static final int MOST = 160;
    final Handler main = new Handler(Looper.getMainLooper());
    Bar bar;
    /** Everything that was shown to the AI, by number. A thing keeps its number for as long as it is there, so only news has to be told after a step. */
    private final Map<Integer, AccessibilityNodeInfo> known = new HashMap<>();
    private final Map<AccessibilityNodeInfo, Integer> numbers = new HashMap<>();
    private final Map<Integer, String> names = new HashMap<>();
    private int count;
    private volatile long moved; // when something on the screen last changed
    private int shotWidth, shotHeight;

    @Override
    protected void onServiceConnected() {
        on = this;
        bar = new Bar(this);
        bar.cover(OmniActivity.covers());
        OmniActivity.helper(true);
        if (Updated.fresh(this)) startActivity(new Intent(this, OmniActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    @Override public void onAccessibilityEvent(AccessibilityEvent e) { if (e.getPackageName() == null || !getPackageName().contentEquals(e.getPackageName())) moved = SystemClock.uptimeMillis(); }
    @Override public void onInterrupt() {}
    @Override public void onConfigurationChanged(Configuration c) { 
        super.onConfigurationChanged(c);
        if (bar == null) return;
        if (bar.density() == getResources().getDisplayMetrics().density) { bar.turned(); return; }
        bar.remove(); // everything in it was measured for the old size of the screen
        bar = new Bar(this);
        bar.cover(OmniActivity.covers());
        OmniActivity.helper(true);
    }
    @Override public boolean onUnbind(Intent i) { gone(); return super.onUnbind(i); }
    @Override public void onDestroy() { gone(); super.onDestroy(); }

    private void gone() {
        if (on != this) return;
        on = null;
        if (bar != null) bar.remove();
        OmniActivity.helper(false);
    }

    static Helper need() throws IOException {
        Helper h = on;
        if (h == null) throw new IOException("Screen control is off. The user turns it on in OmniHub, under Omni Agent.");
        return h;
    }

    // looking ---------------------------------------------------------------------
    /** Questions from Android itself, and OmniHub's own screens, belong to the person. The helper must not be able to give itself more rights. */
    private void allowed(CharSequence pkg) throws IOException {
        String p = String.valueOf(pkg);
        if (p.equals(getPackageName())) throw new IOException("This is OmniHub itself. You cannot use its own screens. Go to the app the user means, or ask them.");
        if (p.contains("permissioncontroller") || p.contains("packageinstaller") || p.contains("credentialmanager"))
            throw new IOException("This is a safety question from Android. Only the user may answer it. Tell them what it asks and wait.");
    }

    private AccessibilityWindowInfo window(String named, boolean any) throws IOException {
        AccessibilityWindowInfo best = null;
        StringBuilder names = new StringBuilder();
        for (AccessibilityWindowInfo w : getWindows()) { // the top one comes first
            int type = w.getType();
            boolean app = type == AccessibilityWindowInfo.TYPE_APPLICATION;
            if (!app && !(type == AccessibilityWindowInfo.TYPE_SYSTEM && w.isActive())) continue;
            if (named.isEmpty()) {
                if (w.isFocused() || w.isActive()) return w;
                if (best == null && app) best = w;
                continue;
            }
            String title = title(w), n = named.toLowerCase();
            if (title.toLowerCase().contains(n) || n.contains(title.toLowerCase()) && !title.isEmpty()) return w;
            names.append(names.length() > 0 ? ", " : "").append(title);
        }
        if (best != null && !any) throw new Early("No window is in front."); // between two pages none is, and the next best one would be the wrong one
        if (best == null) throw new Early(named.isEmpty() ? "No app is open on the screen. Take a screenshot to see it." : "No open window has that name. Open: " + names);
        return best;
    }

    private String label(CharSequence pkg) {
        try {
            PackageManager m = getPackageManager();
            ApplicationInfo i = m.getApplicationInfo(String.valueOf(pkg), 0);
            return String.valueOf(m.getApplicationLabel(i));
        } catch (PackageManager.NameNotFoundException e) { return String.valueOf(pkg); }
    }

    private String title(AccessibilityWindowInfo w) {
        AccessibilityNodeInfo r = w.getRoot();
        String app = r == null ? "" : label(r.getPackageName()), t = w.getTitle() == null ? "" : w.getTitle().toString();
        return t.isEmpty() || t.equals(app) ? app : app.isEmpty() ? t : app + ": " + t;
    }

    /** Not there, or not there yet. */
    private static class Early extends IOException { Early(String why) { super(why); } }
    /** An app that has just been opened shows nothing for a moment, so an empty page gets a second look. */
    JSONObject read(String find, String named, boolean text) throws IOException, JSONException, InterruptedException {
        for (long begin = SystemClock.uptimeMillis(); ; ) {
            boolean last = SystemClock.uptimeMillis() - begin > (find.isEmpty() && named.isEmpty() ? 3000 : 1200);
            try {
                JSONObject got = look(find, named, text, last);
                if (last || !bare(got.getJSONArray("items"))) return got;
            } catch (Early e) { if (last || SystemClock.uptimeMillis() - Math.max(begin, moved) > 1000) throw e; }
            Thread.sleep(150);
        }
    }
    private static boolean bare(JSONArray items) {
        for (int i = 0; i < items.length(); i++) if (!items.optJSONObject(i).optString("name").isEmpty()) return false;
        return true;
    }
    /** One thing on the screen, and the way to it from the top. The way tells what belongs together. */
    private static class Thing {
        AccessibilityNodeInfo node; JSONObject o; String name; int[] way; boolean shown;
    }
    private JSONObject look(String find, String named, boolean text, boolean any) throws IOException, JSONException {
        if (Build.VERSION.SDK_INT >= 33) clearCache();
        AccessibilityWindowInfo w = window(named, any);
        AccessibilityNodeInfo root = w.getRoot();
        if (root == null) throw new Early("Android does not let helpers read this screen. Take a screenshot and use touch instead.");
        allowed(root.getPackageName());
        Rect screen = new Rect();
        w.getBoundsInScreen(screen);
        List<Thing> all = new ArrayList<>();
        walk(root, all, screen, new int[64], 0, text ? 1500 : 160);
        JSONArray items = new JSONArray();
        String[] want = find.toLowerCase().trim().split("\\s+");
        synchronized (known) {
            if (known.size() > 1200) { known.clear(); numbers.clear(); names.clear(); } // the numbers go on, so an old one never means something new
            String last = "";
            for (Thing t : all) {
                if (!text && t.o.optString("kind").equals("text") && t.name.equals(last)) continue; // a tick box and its label say the same
                last = t.name;
                if (text && (t.name.isEmpty() || t.o.optString("kind").equals("list"))) continue;
                String full = (t.name + " " + t.o.optString("value")).toLowerCase();
                boolean fits = true;
                for (String x : want) fits &= full.contains(x);
                if (!fits) continue;
                if (items.length() >= (text ? 2 * MOST : MOST)) break;
                t.shown = true;
                Integer id = numbers.get(t.node);
                if (id == null) numbers.put(t.node, id = ++count);
                known.put(id, t.node);
                names.put(id, called(t.node));
                items.put(t.o.put("id", id));
            }
        }
        if (!text) apart(all);
        JSONArray others = new JSONArray();
        for (AccessibilityWindowInfo x : getWindows()) if (x.getType() == AccessibilityWindowInfo.TYPE_APPLICATION && x.getId() != w.getId()) others.put(title(x));
        return new JSONObject().put("title", title(w)).put("items", items).put("others", others).put("more", items.length() >= (text ? 2 * MOST : MOST));
    }

    /** Ten buttons called "Delete" are told apart by the words that stand closest to each of them. */
    private static void apart(List<Thing> all) throws JSONException {
        Map<String, List<Thing>> same = new HashMap<>();
        for (Thing t : all) if (!t.o.optString("kind").equals("text") && !t.o.optString("kind").equals("list")) same.computeIfAbsent(t.o.optString("kind") + t.name, k -> new ArrayList<>()).add(t);
        for (List<Thing> twins : same.values()) {
            if (twins.size() < 2 && !twins.get(0).name.isEmpty() || twins.size() > 60) continue;
            for (Thing t : twins) {
                if (!t.shown) continue;
                int alone = 0, best = 0;
                for (Thing x : twins.size() > 1 ? twins : all) { // a nameless one is told apart from everything else that can be used
                    if (x == t || x.o.optString("kind").equals("text") || twins.size() < 2 && shared(t.way, x.way) == x.way.length) continue;
                    alone = Math.max(alone, shared(t.way, x.way));
                }
                String near = "";
                for (Thing x : all) {
                    int n = shared(t.way, x.way);
                    if (x != t && n > alone && n > best && !x.name.isEmpty() && !x.name.equals(t.name)) { best = n; near = x.name; }
                }
                if (!near.isEmpty()) t.o.put("in", near.length() > 60 ? near.substring(0, 60) + "…" : near);
            }
        }
    }
    private static String level(AccessibilityNodeInfo.RangeInfo g) {
        float all = g.getMax() - g.getMin();
        return all > 0 ? Math.round((g.getCurrent() - g.getMin()) * 100 / all) + "%" : String.valueOf(g.getCurrent());
    }
    private static int shared(int[] a, int[] b) {
        int n = 0;
        while (n < a.length && n < b.length && a[n] == b[n]) n++;
        return n;
    }

    private static String text(CharSequence c) { return c == null ? "" : c.toString().replaceAll("\\s+", " ").trim(); }
    private static String own(AccessibilityNodeInfo n) {
        String t = n.isPassword() ? "" : text(n.getText()), d = text(n.getContentDescription());
        if (n.isEditable()) { // its text is what is in it, and not what it is called
            String hint = text(n.getHintText());
            AccessibilityNodeInfo by = n.getLabeledBy();
            return !d.isEmpty() ? d : by != null && !text(by.getText()).isEmpty() ? text(by.getText()) : hint;
        }
        return !t.isEmpty() ? t : d;
    }
    private static void inner(AccessibilityNodeInfo n, StringBuilder out, int depth) {
        for (int i = 0; i < n.getChildCount() && out.length() < 140 && depth < 12; i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            if (c == null || !c.isVisibleToUser() || c.isClickable() || c.isEditable()) continue;
            String t = own(c);
            if (!t.isEmpty()) out.append(out.length() > 0 ? ", " : "").append(t); else inner(c, out, depth + 1);
        }
    }
    private static String called(AccessibilityNodeInfo n) {
        String t = own(n);
        if (!t.isEmpty()) return t;
        StringBuilder b = new StringBuilder();
        inner(n, b, 0);
        if (b.length() > 0 || n.getViewIdResourceName() == null) return b.toString();
        String id = n.getViewIdResourceName();
        return id.substring(id.indexOf('/') + 1).replace('_', ' ');
    }

    private void walk(AccessibilityNodeInfo n, List<Thing> out, Rect screen, int[] way, int depth, int most) throws JSONException {
        if (n == null || depth > 60 || out.size() >= 900) return;
        Rect r = new Rect();
        n.getBoundsInScreen(r);
        boolean seen = n.isVisibleToUser() && Rect.intersects(r, screen) && r.width() > 1 && r.height() > 1;
        AccessibilityNodeInfo.RangeInfo range = seen ? n.getRangeInfo() : null;
        boolean slides = range != null && n.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_PROGRESS);
        boolean acts = n.isClickable() || n.isEditable() || n.isCheckable() || slides;
        String name = !seen ? "" : acts ? called(n) : own(n);
        boolean list = seen && n.isScrollable();
        if (seen && (acts || list || !name.isEmpty())) {
            String cls = String.valueOf(n.getClassName());
            String kind = n.isPassword() ? "password field" : n.isEditable() ? "field" : slides ? "slider" : n.isCheckable() ? (cls.contains("Switch") || cls.contains("Toggle") ? "switch" : cls.contains("Radio") ? "choice" : "tick box")
                : n.isClickable() ? (cls.contains("Spinner") ? "drop-down" : "button") : list ? "list" : Build.VERSION.SDK_INT >= 28 && n.isHeading() ? "heading" : "text";
            String value = n.isEditable() && !n.isPassword() && !n.isShowingHintText() ? text(n.getText()) : slides ? level(range) : "";
            Thing t = new Thing();
            t.node = n; t.name = name; t.way = java.util.Arrays.copyOf(way, depth);
            JSONObject o = t.o = new JSONObject().put("kind", kind).put("name", name.length() > most ? name.substring(0, most) + "…" : name);
            if (!value.isEmpty()) o.put("value", value.length() > Math.max(200, most) ? value.substring(0, Math.max(200, most)) + "…" : value);
            if (n.isCheckable()) o.put("on", n.isChecked());
            if (n.isSelected()) o.put("selected", true);
            if (n.isFocused()) o.put("focus", true);
            if (!n.isEnabled()) o.put("off", true);
            if (list) {
                boolean down = n.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_FORWARD), up = n.getActionList().contains(AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_BACKWARD);
                if (down || up) o.put("goes", down && up ? "further down and up" : down ? "further down" : "further up");
            }
            out.add(t);
        }
        boolean told = seen && acts && !n.isEditable(); // the words inside a button are its name already
        for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            way[depth] = i;
            if (told) deeper(c, out, screen, way, depth + 1, most); else walk(c, out, screen, way, depth + 1, most);
        }
    }
    /** Inside a button only other buttons are news. */
    private void deeper(AccessibilityNodeInfo n, List<Thing> out, Rect screen, int[] way, int depth, int most) throws JSONException {
        if (n == null || depth > 60) return;
        if (n.isClickable() || n.isEditable() || n.isCheckable()) { walk(n, out, screen, way, depth, most); return; }
        for (int i = 0; i < n.getChildCount(); i++) { way[depth] = i; deeper(n.getChild(i), out, screen, way, depth + 1, most); }
    }

    private AccessibilityNodeInfo node(int id) throws IOException {
        AccessibilityNodeInfo n;
        String before;
        synchronized (known) { n = known.get(id); before = names.get(id); }
        if (n == null || !n.refresh()) throw new IOException("Number " + id + " is not on the screen any more. Read the screen again.");
        allowed(n.getPackageName());
        String now = called(n); // lists use the same row again for something else when they move
        if (!now.equals(before) && !n.isEditable()) throw new IOException("Number " + id + " is now “" + now + "” and not “" + before + "” any more. Nothing was pressed. Read the screen again.");
        return n;
    }

    /** What pressing number id, or the place x, y of the last picture, would hit. OmniHub asks the person first when it sends, buys or deletes something. */
    /** Which half of the screen the window in front has: left, right or full. */
    String placed() throws Exception {
        Thread.sleep(500);
        settle();
        Rect r = new Rect();
        window("", true).getBoundsInScreen(r);
        int wide = size().x;
        return r.width() > wide * 0.75 ? "full" : r.centerX() < wide / 2 ? "left" : "right";
    }

    JSONObject at(JSONObject a) throws IOException, JSONException {
        AccessibilityNodeInfo n = null;
        if (a.has("id")) n = node(a.getInt("id"));
        else {
            Point p = place(a.getDouble("x"), a.getDouble("y"));
            for (AccessibilityWindowInfo w : getWindows()) {
                if (w.getType() == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY) continue;
                Rect r = new Rect();
                w.getBoundsInScreen(r);
                if (!r.contains(p.x, p.y)) continue;
                AccessibilityNodeInfo root = w.getRoot();
                if (root == null) break;
                allowed(root.getPackageName());
                n = under(root, p, 0);
                break;
            }
        }
        while (n != null && !n.isClickable() && !n.isEditable() && n.getParent() != null) n = n.getParent();
        return new JSONObject().put("name", n == null ? "" : called(n)).put("field", n != null && n.isEditable());
    }
    private static AccessibilityNodeInfo under(AccessibilityNodeInfo n, Point p, int depth) {
        Rect r = new Rect();
        n.getBoundsInScreen(r);
        if (!r.contains(p.x, p.y) || !n.isVisibleToUser() || depth > 60) return null;
        for (int i = n.getChildCount() - 1; i >= 0; i--) {
            AccessibilityNodeInfo c = n.getChild(i), hit = c == null ? null : under(c, p, depth + 1);
            if (hit != null) return hit;
        }
        return n;
    }

    // acting -----------------------------------------------------------------------
    void use(int id, String what, String text) throws Exception {
        AccessibilityNodeInfo n = node(id);
        Rect r = new Rect();
        n.getBoundsInScreen(r);
        switch (what) {
            case "fill": {
                if (n.isPassword()) throw new IOException("This is a password field. Ask the user to fill it in.");
                if (!n.isEditable()) throw new IOException("Number " + id + " is not a field.");
                Bundle b = new Bundle();
                b.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text);
                n.performAction(AccessibilityNodeInfo.ACTION_FOCUS);
                boolean took = n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, b);
                if (took) { Thread.sleep(60); took = !n.refresh() || text.isEmpty() || !text(n.getText()).isEmpty(); } // some say yes and do nothing
                if (!took) { focus(n, r); key("ctrl+a"); type(text); }
                break;
            }
            case "type": focus(n, r); type(text); break;
            case "enter":
                n.performAction(AccessibilityNodeInfo.ACTION_FOCUS);
                if (Build.VERSION.SDK_INT < 30 || !n.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.getId())) {
                    if (!writing()) throw new IOException("Enter does nothing here. Press the button next to the field instead.");
                    key("enter");
                }
                break;
            case "set": {
                AccessibilityNodeInfo.RangeInfo g = n.getRangeInfo();
                if (g == null) throw new IOException("Number " + id + " is not a slider.");
                float to;
                try { to = text.trim().endsWith("%") ? g.getMin() + (g.getMax() - g.getMin()) * Float.parseFloat(text.trim().replace("%", "")) / 100 : Float.parseFloat(text.trim()); }
                catch (NumberFormatException e) { throw new IOException("Give the new value as text, such as 40 or 40%."); }
                Bundle b = new Bundle();
                b.putFloat(AccessibilityNodeInfo.ACTION_ARGUMENT_PROGRESS_VALUE, Math.max(g.getMin(), Math.min(g.getMax(), to)));
                if (!n.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_PROGRESS.getId(), b)) throw new IOException("This slider cannot be set. Drag it with touch.");
                break;
            }
            case "double": stroke(new int[][] {{r.centerX(), r.centerY()}}, 40); stroke(new int[][] {{r.centerX(), r.centerY()}}, 40); break;
            case "scroll_down": case "scroll_up": {
                AccessibilityNodeInfo s = n;
                while (s != null && !s.isScrollable()) s = s.getParent();
                if (s == null) throw new IOException("Nothing here scrolls. Use swipe.");
                if (!s.performAction(what.equals("scroll_down") ? AccessibilityNodeInfo.ACTION_SCROLL_FORWARD : AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD)) throw new IOException("It does not scroll any further.");
                break;
            }
            default: {
                if (what.equals("menu") && n.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_CONTEXT_CLICK.getId())) break; // a right click
                boolean hold = what.equals("hold") || what.equals("menu");
                AccessibilityNodeInfo c = n;
                while (c != null && !(hold ? c.isLongClickable() : c.isClickable())) c = c.getParent();
                if (c != null && c.performAction(hold ? AccessibilityNodeInfo.ACTION_LONG_CLICK : AccessibilityNodeInfo.ACTION_CLICK)) break;
                stroke(new int[][] {{r.centerX(), r.centerY()}}, hold ? 700 : 60); // some apps draw buttons that only a finger can press
            }
        }
        if (!what.startsWith("scroll")) bar.ring(r, "", 450);
        settle();
    }

    private void focus(AccessibilityNodeInfo n, Rect r) throws Exception {
        if (n.isPassword()) throw new IOException("This is a password field. Ask the user to fill it in.");
        if (n.isFocused() && writing()) return;
        n.performAction(AccessibilityNodeInfo.ACTION_FOCUS);
        for (int i = 0; i < 12 && !writing(); i++) {
            if (i == 3) stroke(new int[][] {{r.centerX(), r.centerY()}}, 60);
            Thread.sleep(80);
        }
    }

    /** The field that has the cursor, in the way a keyboard sees it. This also reaches documents that draw their own text. */
    private boolean writing() { return Build.VERSION.SDK_INT >= 33 && getInputMethod() != null && getInputMethod().getCurrentInputStarted() && getInputMethod().getCurrentInputConnection() != null; }
    private void open() throws IOException {
        if (Build.VERSION.SDK_INT < 33) throw new IOException("This needs Android 13. Use fill in use_screen.");
        if (!writing()) throw new IOException("No text field has the cursor. Press into the field first.");
        EditorInfo e = getInputMethod().getCurrentInputEditorInfo();
        if (e == null) return;
        allowed(e.packageName);
        int kind = e.inputType & InputType.TYPE_MASK_CLASS, sort = e.inputType & InputType.TYPE_MASK_VARIATION;
        if (kind == InputType.TYPE_CLASS_TEXT && (sort == InputType.TYPE_TEXT_VARIATION_PASSWORD || sort == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD || sort == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD)
            || kind == InputType.TYPE_CLASS_NUMBER && sort == InputType.TYPE_NUMBER_VARIATION_PASSWORD) throw new IOException("This is a password field. Ask the user to fill it in.");
    }
    void type(String text) throws IOException {
        open();
        if (Build.VERSION.SDK_INT >= 33) getInputMethod().getCurrentInputConnection().commitText(text, 1, null);
    }
    private static final Map<String, Integer> KEYS = new HashMap<>();
    static {
        Object[] all = {"enter", KeyEvent.KEYCODE_ENTER, "tab", KeyEvent.KEYCODE_TAB, "escape", KeyEvent.KEYCODE_ESCAPE, "esc", KeyEvent.KEYCODE_ESCAPE, "backspace", KeyEvent.KEYCODE_DEL, "delete", KeyEvent.KEYCODE_FORWARD_DEL, "space", KeyEvent.KEYCODE_SPACE,
            "up", KeyEvent.KEYCODE_DPAD_UP, "down", KeyEvent.KEYCODE_DPAD_DOWN, "left", KeyEvent.KEYCODE_DPAD_LEFT, "right", KeyEvent.KEYCODE_DPAD_RIGHT, "home", KeyEvent.KEYCODE_MOVE_HOME, "end", KeyEvent.KEYCODE_MOVE_END,
            "page_up", KeyEvent.KEYCODE_PAGE_UP, "page_down", KeyEvent.KEYCODE_PAGE_DOWN};
        for (int i = 0; i < all.length; i += 2) KEYS.put((String) all[i], (Integer) all[i + 1]);
    }
    /** "enter", "ctrl+a", "shift+tab". Android lets a helper send keys only to a text field. Arrows and OK also move through menus. */
    void key(String keys) throws IOException {
        String[] parts = keys.toLowerCase().replace(" ", "").split("\\+");
        String last = parts[parts.length - 1];
        int meta = 0;
        for (int i = 0; i < parts.length - 1; i++) {
            if (parts[i].equals("ctrl")) meta |= KeyEvent.META_CTRL_ON | KeyEvent.META_CTRL_LEFT_ON;
            else if (parts[i].equals("shift")) meta |= KeyEvent.META_SHIFT_ON | KeyEvent.META_SHIFT_LEFT_ON;
            else if (parts[i].equals("alt")) meta |= KeyEvent.META_ALT_ON | KeyEvent.META_ALT_LEFT_ON;
            else throw new IOException("There is no key called " + parts[i] + ".");
        }
        Integer code = KEYS.get(last);
        if (code == null && last.length() == 1) { code = KeyEvent.keyCodeFromString("KEYCODE_" + last.toUpperCase()); if (code == KeyEvent.KEYCODE_UNKNOWN) code = null; }
        if (code == null) throw new IOException("There is no key called " + last + ".");
        if (!writing()) {
            int go = meta != 0 || Build.VERSION.SDK_INT < 33 ? 0 : last.equals("up") ? GLOBAL_ACTION_DPAD_UP : last.equals("down") ? GLOBAL_ACTION_DPAD_DOWN : last.equals("left") ? GLOBAL_ACTION_DPAD_LEFT : last.equals("right") ? GLOBAL_ACTION_DPAD_RIGHT : 0;
            if (last.startsWith("esc")) go = GLOBAL_ACTION_BACK;
            if (go != 0 && performGlobalAction(go)) return;
        }
        open();
        if (Build.VERSION.SDK_INT < 33) return;
        int menu = (meta & KeyEvent.META_CTRL_ON) == 0 ? 0 : last.equals("a") ? android.R.id.selectAll : last.equals("c") ? android.R.id.copy : last.equals("v") ? android.R.id.paste : last.equals("x") ? android.R.id.cut : 0;
        if (menu != 0) { getInputMethod().getCurrentInputConnection().performContextMenuAction(menu); return; }
        long now = SystemClock.uptimeMillis();
        for (int way : new int[] {KeyEvent.ACTION_DOWN, KeyEvent.ACTION_UP}) getInputMethod().getCurrentInputConnection().sendKeyEvent(new KeyEvent(now, now, way, code, 0, meta, android.view.KeyCharacterMap.VIRTUAL_KEYBOARD, 0, KeyEvent.FLAG_SOFT_KEYBOARD | KeyEvent.FLAG_KEEP_TOUCH_MODE));
    }

    /** Moves the biggest list on the screen, for "scroll down" without an AI. */
    void scroll(boolean down) throws Exception {
        AccessibilityNodeInfo root = window("", true).getRoot(), best = null;
        if (root == null) throw new IOException("Nothing here scrolls.");
        allowed(root.getPackageName());
        List<AccessibilityNodeInfo> todo = new ArrayList<>();
        todo.add(root);
        AccessibilityNodeInfo.AccessibilityAction go = down ? AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_FORWARD : AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_BACKWARD;
        long size = 0;
        for (int i = 0; i < todo.size() && i < 1500; i++) {
            AccessibilityNodeInfo n = todo.get(i);
            if (n == null || !n.isVisibleToUser()) continue;
            Rect r = new Rect();
            n.getBoundsInScreen(r);
            if (n.isScrollable() && r.height() > 1.2 * getResources().getDisplayMetrics().density * 100 && (long) r.width() * r.height() > size && n.getActionList().contains(go)) { size = (long) r.width() * r.height(); best = n; }
            for (int k = 0; k < n.getChildCount(); k++) todo.add(n.getChild(k));
        }
        if (best == null || !best.performAction(go.getId())) throw new IOException(down ? "This is the end." : "This is the top.");
        settle();
    }

    private Point place(double x, double y) throws IOException {
        if (shotWidth == 0) throw new IOException("Take a screenshot first, so you know where things are.");
        if (x < 0 || y < 0 || x >= shotWidth || y >= shotHeight) throw new IOException("That place is outside the picture, which is " + shotWidth + " by " + shotHeight + ".");
        Point s = size();
        return new Point((int) (x * s.x / shotWidth), (int) (y * s.y / shotHeight));
    }

    Point size() {
        WindowManager m = getSystemService(WindowManager.class);
        if (Build.VERSION.SDK_INT >= 30) { Rect r = m.getMaximumWindowMetrics().getBounds(); return new Point(r.width(), r.height()); }
        Point p = new Point();
        m.getDefaultDisplay().getRealSize(p);
        return p;
    }

    /** Two fingers that move apart or together. */
    private void pinch(Point p, boolean in) throws Exception {
        Point s = size();
        int near = Math.min(s.x, s.y) / 14, far = Math.min(s.x, s.y) / 4;
        GestureDescription.Builder g = new GestureDescription.Builder();
        for (int side : new int[] {-1, 1}) {
            Path line = new Path();
            line.moveTo(Math.max(1, Math.min(s.x - 2, p.x + side * (in ? near : far))), p.y);
            line.lineTo(Math.max(1, Math.min(s.x - 2, p.x + side * (in ? far : near))), p.y);
            g.addStroke(new GestureDescription.StrokeDescription(line, 0, 400));
        }
        gesture(g.build(), 400);
    }
    private void stroke(int[][] at, int ms) throws Exception {
        Path p = new Path();
        p.moveTo(at[0][0], at[0][1]);
        for (int i = 1; i < at.length; i++) p.lineTo(at[i][0], at[i][1]);
        gesture(new GestureDescription.Builder().addStroke(new GestureDescription.StrokeDescription(p, 0, Math.max(1, Math.min(ms, 55000)))).build(), ms);
    }
    private void gesture(GestureDescription g, int ms) throws Exception {
        CountDownLatch done = new CountDownLatch(1);
        boolean[] ok = {false};
        bar.aside(true); // the bar must not catch the finger
        try {
            boolean begun = dispatchGesture(g, new GestureResultCallback() {
                @Override public void onCompleted(GestureDescription d) { ok[0] = true; done.countDown(); }
                @Override public void onCancelled(GestureDescription d) { done.countDown(); }
            }, main);
            if (!begun || !done.await(ms + 3000L, TimeUnit.MILLISECONDS) || !ok[0]) throw new IOException("The touch was interrupted, perhaps because the user touched the screen.");
        } finally { bar.aside(false); }
    }

    /** One movement of a finger, or one of Android's own buttons. Places are those of the last picture. */
    void touch(JSONObject a) throws Exception {
        String what = a.getString("do");
        int global = what.equals("back") ? GLOBAL_ACTION_BACK : what.equals("home") ? GLOBAL_ACTION_HOME : what.equals("recents") ? GLOBAL_ACTION_RECENTS : what.equals("notifications") ? GLOBAL_ACTION_NOTIFICATIONS : what.equals("split") ? GLOBAL_ACTION_TOGGLE_SPLIT_SCREEN : 0;
        if (global != 0) { if (!performGlobalAction(global)) throw new IOException("Android refused that."); return; }
        if (what.equals("wait")) { Thread.sleep((long) (1000 * Math.min(a.optDouble("seconds", 1), 20))); return; }
        if (what.equals("key")) { key(a.optString("text")); return; }
        if (what.equals("type")) { type(a.optString("text")); return; }
        at(a); // refuses OmniHub itself and Android's own questions
        Point p = place(a.getDouble("x"), a.getDouble("y"));
        if (what.equals("tap")) { stroke(new int[][] {{p.x, p.y}}, 60); bar.ring(new Rect(p.x - 30, p.y - 30, p.x + 30, p.y + 30), "", 450); return; }
        if (what.equals("double_tap")) { stroke(new int[][] {{p.x, p.y}}, 40); stroke(new int[][] {{p.x, p.y}}, 40); return; }
        if (what.equals("hold")) { stroke(new int[][] {{p.x, p.y}}, (int) (1000 * a.optDouble("seconds", 0.8))); return; }
        if (what.startsWith("zoom")) { pinch(p, what.equals("zoom_in")); return; }
        Point q = place(a.getDouble("to_x"), a.getDouble("to_y"));
        stroke(new int[][] {{p.x, p.y}, {q.x, q.y}}, (int) (1000 * a.optDouble("seconds", what.equals("drag") ? 0.9 : 0.25)));
    }

    /** Waits until the screen has stopped changing, so the next look shows the result. */
    void settle() throws InterruptedException {
        long begin = SystemClock.uptimeMillis();
        Thread.sleep(180);
        while (SystemClock.uptimeMillis() - begin < 1800 && SystemClock.uptimeMillis() - moved < 220) Thread.sleep(40);
    }

    JSONObject shot(int edge) throws Exception {
        if (Build.VERSION.SDK_INT < 30) throw new IOException("This Android version cannot take pictures of the screen. Use read_screen.");
        bar.hide(true);
        try {
            Thread.sleep(70); // until the bar is off the screen
            for (int tries = 0; ; tries++) {
                Bitmap[] got = {null};
                int[] bad = {0};
                CountDownLatch done = new CountDownLatch(1);
                takeScreenshot(Display.DEFAULT_DISPLAY, Runnable::run, new TakeScreenshotCallback() {
                    @Override public void onSuccess(ScreenshotResult r) {
                        try (HardwareBuffer b = r.getHardwareBuffer()) { Bitmap hard = Bitmap.wrapHardwareBuffer(b, r.getColorSpace()); got[0] = hard == null ? null : hard.copy(Bitmap.Config.ARGB_8888, false); }
                        done.countDown();
                    }
                    @Override public void onFailure(int code) { bad[0] = code; done.countDown(); }
                });
                if (!done.await(5, TimeUnit.SECONDS)) throw new IOException("The picture took too long.");
                if (got[0] != null) return picture(got[0], edge);
                if (bad[0] != ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT || tries > 5) throw new IOException(bad[0] == 6 ? "This app does not allow pictures of its screen. Use read_screen, or ask the user." : "The picture could not be taken.");
                Thread.sleep(350);
            }
        } finally { bar.hide(false); }
    }

    private JSONObject picture(Bitmap b, int edge) throws JSONException {
        float f = Math.min(1f, (float) edge / Math.max(b.getWidth(), b.getHeight()));
        Bitmap s = f < 1 ? Bitmap.createScaledBitmap(b, Math.round(b.getWidth() * f), Math.round(b.getHeight() * f), true) : b;
        shotWidth = s.getWidth();
        shotHeight = s.getHeight();
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        s.compress(Bitmap.CompressFormat.JPEG, 82, out);
        return new JSONObject().put("image", Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)).put("width", shotWidth).put("height", shotHeight);
    }

    /** Where to draw a ring, in real pixels. */
    void point(JSONObject a) throws Exception {
        Rect r = new Rect();
        if (a.has("id")) node(a.getInt("id")).getBoundsInScreen(r);
        else { Point p = place(a.getDouble("x"), a.getDouble("y")); r.set(p.x - 40, p.y - 40, p.x + 40, p.y + 40); }
        bar.ring(r, a.optString("text"), 5000);
    }
}
