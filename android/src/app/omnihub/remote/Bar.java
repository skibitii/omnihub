package app.omnihub.remote;

import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Point;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.text.InputType;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityWindowInfo;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.json.JSONException;
import org.json.JSONObject;

/** The small box on top of other apps. The top line is the person, the text under it is the helper. Closed, it is a round button at the edge. */
class Bar {
    private static final int BACK = 0xff18191c, EDGE = 0xff3a3d45, INK = 0xffededf0, SOFT = 0xffb9bbc4, DIM = 0xff8b8e99, ROLE = 0xffb8a0ff, BAD = 0xfff58a7a, RAISED = 0xff2a2c32;
    private static final int THROUGH = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL;

    private final Helper c;
    private final WindowManager wm;
    private final SharedPreferences prefs;
    private final float dp;
    private final FrameLayout box;
    private final LinearLayout card, ask;
    private final ImageView bubble;
    private final EditText field;
    private final TextView heard, says, question;
    private final ScrollView scroll;
    private final Glyph ear, end;
    private final Ring ring;
    private final Hat hat;
    private final WindowManager.LayoutParams at, ringAt;
    private String mode = "off", asked = "", name = "Omni";
    private boolean added, ringAdded, busy, typing, laptop, covered, shut, leads;
    private int left, bottom;

    Bar(Helper c) {
        this.c = c;
        wm = c.getSystemService(WindowManager.class);
        prefs = c.getSharedPreferences("bar", Context.MODE_PRIVATE);
        dp = c.getResources().getDisplayMetrics().density;

        box = new FrameLayout(c) {
            @Override public boolean dispatchKeyEvent(KeyEvent e) {
                if (e.getKeyCode() != KeyEvent.KEYCODE_BACK && e.getKeyCode() != KeyEvent.KEYCODE_ESCAPE) return super.dispatchKeyEvent(e);
                if (e.getAction() == KeyEvent.ACTION_UP) write(false);
                return true;
            }
            @Override public boolean dispatchTouchEvent(MotionEvent e) {
                if (e.getAction() == MotionEvent.ACTION_OUTSIDE && typing) write(false);
                return super.dispatchTouchEvent(e);
            }
        };
        card = new LinearLayout(c);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(round(BACK, 22, EDGE));
        LinearLayout top = new LinearLayout(c);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setPadding(px(5), 0, px(5), 0);
        ear = new Glyph(c, "dot");
        ear.setOnClickListener(v -> OmniActivity.bar("listen", ""));
        field = new EditText(c);
        field.setBackground(null);
        field.setTextColor(INK);
        field.setHintTextColor(DIM);
        field.setTextSize(15);
        field.setSingleLine(true);
        field.setPadding(px(6), px(12), px(6), px(12));
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        field.setImeOptions(EditorInfo.IME_ACTION_SEND | EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_FLAG_NO_FULLSCREEN);
        field.setOnEditorActionListener((v, action, e) -> {
            if (e != null && e.getAction() != KeyEvent.ACTION_DOWN) return true;
            String t = field.getText().toString().trim();
            field.setText("");
            write(false);
            if (!t.isEmpty()) OmniActivity.bar("say", t);
            return true;
        });
        field.setOnTouchListener(new Drag(() -> write(true)));
        heard = text(15, SOFT);
        heard.setSingleLine(true);
        heard.setEllipsize(TextUtils.TruncateAt.START);
        heard.setPadding(px(6), 0, px(6), 0);
        heard.setVisibility(View.GONE);
        end = new Glyph(c, "close");
        end.setOnClickListener(v -> { if (busy) OmniActivity.bar("stop", ""); else OmniActivity.bar("close", ""); });
        top.addView(ear, px(44), px(48));
        top.addView(field, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        top.addView(heard, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        top.addView(end, px(44), px(48));
        top.setOnTouchListener(new Drag(null));
        card.addView(top);

        says = text(15, INK);
        says.setLineSpacing(0, 1.12f);
        says.setPadding(px(16), 0, px(16), px(14));
        says.setOnClickListener(v -> { if (leads) OmniActivity.bar("front", ""); });
        scroll = new ScrollView(c) {
            @Override protected void onMeasure(int w, int h) { super.onMeasure(w, View.MeasureSpec.makeMeasureSpec(px(210), View.MeasureSpec.AT_MOST)); }
        };
        scroll.addView(says);
        card.addView(scroll);

        ask = new LinearLayout(c);
        ask.setOrientation(LinearLayout.VERTICAL);
        ask.setPadding(px(16), 0, px(12), px(12));
        question = text(15, INK);
        question.setPadding(0, 0, 0, px(10));
        ask.addView(question);
        LinearLayout both = new LinearLayout(c);
        both.addView(button("Yes", ROLE, 0xff111215, "yes"), new LinearLayout.LayoutParams(0, px(44), 1));
        View gap = new View(c);
        both.addView(gap, px(8), 1);
        both.addView(button("No", RAISED, INK, "no"), new LinearLayout.LayoutParams(0, px(44), 1));
        ask.addView(both);
        card.addView(ask);

        bubble = new ImageView(c);
        bubble.setImageDrawable(c.getPackageManager().getApplicationIcon(c.getApplicationInfo()));
        bubble.setOnTouchListener(new Drag(() -> OmniActivity.bar("open", "")));
        bubble.setClipToOutline(true);
        GradientDrawable circle = new GradientDrawable();
        circle.setShape(GradientDrawable.OVAL);
        circle.setColor(0xff18191c);
        bubble.setBackground(circle);
        box.addView(card, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        hat = new Hat(c);
        box.addView(hat, px(56), px(48));
        box.addView(bubble, px(52), px(52));

        at = params(THROUGH | WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH);
        at.gravity = Gravity.BOTTOM | Gravity.LEFT;
        ring = new Ring(c);
        ringAt = params(THROUGH | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN);
        ringAt.width = ringAt.height = WindowManager.LayoutParams.MATCH_PARENT;
        if (Build.VERSION.SDK_INT >= 30) { ringAt.setFitInsetsTypes(0); ringAt.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS; }
        mode = prefs.getString("mode", "off");
        name = prefs.getString("name", name);
        draw("", "", true);
    }

    private static WindowManager.LayoutParams params(int flags) {
        return new WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY, flags, PixelFormat.TRANSLUCENT);
    }
    private int px(float n) { return Math.round(n * dp); }
    private GradientDrawable round(int color, float r, int edge) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(px(r));
        if (edge != 0) d.setStroke(px(1), edge);
        return d;
    }
    private TextView text(int size, int color) { TextView t = new TextView(c); t.setTextSize(size); t.setTextColor(color); return t; }
    private TextView button(String label, int back, int ink, String says) {
        TextView t = text(15, ink);
        t.setText(label);
        t.setGravity(Gravity.CENTER);
        t.setBackground(round(back, 12, 0));
        t.setOnClickListener(v -> { if (!asked.isEmpty()) OmniActivity.bar(says, asked); });
        return t;
    }

    /** While the person looks at OmniHub itself, the box would only be in the way. */
    void cover(boolean on) { if (on == covered) return; covered = on; draw(null, null, true); }
    private final Runnable clear = this::empty;
    private void empty() {
        says.setText("");
        if (shut) { shut = false; mode = "bubble"; prefs.edit().putString("mode", mode).apply(); OmniActivity.bar("closed", ""); }
        draw(null, null, true);
    }

    /** What the page wants to show. Whatever it leaves out stays as it is. */
    void show(JSONObject a) throws JSONException {
        laptop = a.optBoolean("laptop", laptop);
        if (a.has("name")) name = a.getString("name");
        dressing = a.optBoolean("hat", dressing);
        boolean moved = a.has("mode") && !a.getString("mode").equals(mode);
        if (a.has("mode")) mode = a.getString("mode");
        prefs.edit().putString("mode", mode).putString("name", name).apply();
        if (a.has("text")) leads = false;
        if (a.has("leads")) leads = a.getBoolean("leads"); // a tap on these words opens OmniHub
        if (a.has("busy")) busy = a.getBoolean("busy");
        if (a.has("ear")) { ear.kind = a.getString("ear"); ear.invalidate(); }
        if (a.has("ask")) { asked = a.getString("ask"); question.setText(a.optString("question")); }
        if (a.has("mode") || a.has("text") || a.has("busy") || a.has("ask")) { box.removeCallbacks(clear); c.main.removeCallbacks(clear); shut = false; }
        if (a.has("away")) { shut = a.optBoolean("shut"); c.main.postDelayed(clear, a.getLong("away")); } // an answer stays as long as it takes to read it
        draw(a.has("text") ? a.getString("text") : null, a.has("heard") ? a.getString("heard") : null, moved || a.has("ask") && mode.equals("open"));
        if (a.optBoolean("write")) write(true); else if (a.has("write") && typing) write(false);
    }

    private boolean gone, dressing = true;
    private void draw(String text, String hears, boolean moved) {
        if (gone) return;
        if (text != null) { says.setText(text); scroll.post(() -> scroll.fullScroll(View.FOCUS_DOWN)); }
        if (hears != null) heard.setText(hears);
        boolean open = mode.equals("open");
        card.setVisibility(open ? View.VISIBLE : View.GONE);
        boolean dressed = open && dressing && festive();
        hat.setVisibility(dressed ? View.VISIBLE : View.GONE);
        ((FrameLayout.LayoutParams) card.getLayoutParams()).topMargin = dressed ? px(27) : 0;
        card.requestLayout();
        bubble.setVisibility(mode.equals("bubble") ? View.VISIBLE : View.GONE);
        scroll.setVisibility(says.length() > 0 && asked.isEmpty() ? View.VISIBLE : View.GONE);
        ask.setVisibility(asked.isEmpty() ? View.GONE : View.VISIBLE);
        boolean hearing = heard.length() > 0 && !typing;
        heard.setVisibility(hearing ? View.VISIBLE : View.GONE);
        field.setVisibility(hearing ? View.GONE : View.VISIBLE);
        field.setHint(ear.kind.equals("on") ? "Listening" : ear.kind.equals("sleep") ? "Say “" + name + "” to wake me" : "Ask " + name);
        field.setContentDescription("Tell " + name + " what to do");
        ear.setContentDescription(ear.kind.equals("on") ? "Stop listening" : "Talk to " + name);
        bubble.setContentDescription("Open " + name);
        end.kind = busy ? "stop" : "close";
        end.setContentDescription(busy ? "Stop" : "Close");
        end.invalidate();
        ear.working = busy;
        ear.invalidate();
        if (!open && typing) write(false);
        int flags = busy ? at.flags | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON : at.flags & ~WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON;
        if (flags != at.flags) { at.flags = flags; if (added) wm.updateViewLayout(box, at); }
        if (mode.equals("off") || covered) { if (added) { wm.removeView(box); added = false; } return; }
        if (moved || !added) place();
        if (!added) { wm.addView(box, at); added = true; }
    }

    /** A phone gets it in the middle above the edge, within reach of a thumb. A laptop gets it in the corner, out of the way of the windows. */
    private void place() {
        Point s = c.size();
        boolean open = mode.equals("open"), wide = laptop || s.x / dp >= 600;
        at.width = open ? Math.min(px(wide ? 360 : 420), s.x - px(24)) : px(52);
        String saved = prefs.getString((open ? "box" : "bubble") + (s.x > s.y ? "-wide" : ""), "");
        if (saved.isEmpty()) {
            left = open && !wide ? (s.x - at.width) / 2 : s.x - at.width - px(open ? 20 : 10);
            bottom = px(open ? 14 : wide ? 24 : 150);
        } else {
            String[] p = saved.split(",");
            left = Math.round(Float.parseFloat(p[0]) * s.x);
            bottom = Math.round(Float.parseFloat(p[1]) * s.y);
        }
        settle(s);
    }
    private void settle(Point s) {
        left = Math.max(px(4), Math.min(left, s.x - at.width - px(4)));
        bottom = Math.max(px(4), Math.min(bottom, s.y - px(140)));
        at.x = left;
        at.y = Math.max(bottom, typing ? keyboard(s) : 0);
        if (!asked.isEmpty() && at.width > s.x * 0.7) at.y = (s.y - px(170)) / 2; // who gets it is at the top, and what is sent at the bottom
        if (added) wm.updateViewLayout(box, at);
    }
    String mode() { return mode; }
    float density() { return dp; }
    void turned() { if (added) place(); }

    /** How high the keyboard on the screen is, so the box sits above it. */
    private int keyboard(Point s) {
        for (AccessibilityWindowInfo w : c.getWindows()) {
            if (w.getType() != AccessibilityWindowInfo.TYPE_INPUT_METHOD) continue;
            Rect r = new Rect();
            w.getBoundsInScreen(r);
            if (r.height() > px(60)) return s.y - r.top + px(8);
        }
        return 0;
    }

    /** Only while the person writes here does the box take the keyboard away from the app under it. */
    void write(boolean on) {
        if (!added || on && !mode.equals("open")) return;
        typing = on;
        InputMethodManager keys = c.getSystemService(InputMethodManager.class);
        if (on) at.flags &= ~WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
        else { keys.hideSoftInputFromWindow(field.getWindowToken(), 0); field.clearFocus(); at.flags |= WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE; }
        settle(c.size());
        OmniActivity.bar("typing", on ? "1" : "");
        if (!on) return;
        heard.setText("");
        draw(null, null, false);
        field.postDelayed(() -> { field.requestFocus(); keys.showSoftInput(field, 0); }, 60);
        for (int ms = 250; ms <= 1750; ms += 250) field.postDelayed(() -> { if (typing) settle(c.size()); }, ms);
    }
    void level(float v) { ear.level = v; ear.postInvalidateOnAnimation(); }

    // while the helper works ---------------------------------------------------------
    private void now(Runnable r) {
        CountDownLatch done = new CountDownLatch(1);
        c.main.post(() -> { try { r.run(); } finally { done.countDown(); } });
        try { done.await(1, TimeUnit.SECONDS); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
    }
    /** Out of the picture, so the AI sees the app and not the box. */
    void hide(boolean on) { now(() -> { box.setAlpha(on ? 0 : 1); ring.setAlpha(on ? 0 : 1); }); }
    /** Lets the helper's own finger through. */
    void aside(boolean on) {
        now(() -> { if (!added) return; if (on) at.flags |= WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE; else at.flags &= ~WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE; wm.updateViewLayout(box, at); });
        if (on && added) try { Thread.sleep(50); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
    }
    void ring(Rect r, String label, int ms) {
        c.main.post(() -> {
            ring.around = new RectF(r.left - px(6), r.top - px(6), r.right + px(6), r.bottom + px(6));
            ring.label = label;
            if (!ringAdded) { wm.addView(ring, ringAt); ringAdded = true; }
            ring.invalidate();
            ring.removeCallbacks(ring.away);
            ring.postDelayed(ring.away, ms);
        });
    }
    void remove() {
        gone = true; // an answer may still be waiting to disappear, and its window is no more
        c.main.removeCallbacks(clear);
        if (added) wm.removeView(box);
        if (ringAdded) wm.removeView(ring);
        added = ringAdded = false;
    }

    /** Dragging moves the box; a short touch is a tap. */
    private class Drag implements View.OnTouchListener {
        private final Runnable tap;
        private float x, y;
        private int left0, bottom0;
        private boolean moved;
        Drag(Runnable tap) { this.tap = tap; }
        @Override
        public boolean onTouch(View v, MotionEvent e) {
            if (v == field && typing) return false;
            switch (e.getActionMasked()) {
                case MotionEvent.ACTION_DOWN: x = e.getRawX(); y = e.getRawY(); left0 = left; bottom0 = bottom; moved = false; return true;
                case MotionEvent.ACTION_MOVE:
                    if (!moved && Math.hypot(e.getRawX() - x, e.getRawY() - y) < ViewConfiguration.get(c).getScaledTouchSlop()) return true;
                    moved = true;
                    left = left0 + Math.round(e.getRawX() - x);
                    bottom = bottom0 - Math.round(e.getRawY() - y);
                    settle(c.size());
                    return true;
                case MotionEvent.ACTION_UP:
                    if (!moved) { v.performClick(); if (tap != null) tap.run(); return true; }
                    Point s = c.size();
                    prefs.edit().putString((mode.equals("open") ? "box" : "bubble") + (s.x > s.y ? "-wide" : ""), (float) left / s.x + "," + (float) bottom / s.y).apply();
                    return true;
                default: return true;
            }
        }
    }

    /** The few signs the box needs, drawn here so that they are sharp on every screen. */
    private final class Glyph extends View {
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        String kind;
        boolean working;
        float level;
        Glyph(Context c, String kind) { super(c); this.kind = kind; p.setStrokeCap(Paint.Cap.ROUND); setClickable(true); setFocusable(true); }
        @Override
        protected void onDraw(Canvas g) {
            float x = getWidth() / 2f, y = getHeight() / 2f;
            p.setStyle(Paint.Style.FILL);
            p.setStrokeWidth(px(2));
            switch (kind) {
                case "stop": p.setColor(BAD); g.drawRoundRect(x - px(6), y - px(6), x + px(6), y + px(6), px(2), px(2), p); break;
                case "close": p.setColor(DIM); g.drawLine(x - px(5), y - px(5), x + px(5), y + px(5), p); g.drawLine(x + px(5), y - px(5), x - px(5), y + px(5), p); break;
                case "on":
                    p.setColor(ROLE & 0x40ffffff);
                    g.drawCircle(x, y, px(9) + px(11) * level, p);
                    p.setColor(ROLE);
                    g.drawCircle(x, y, px(6), p);
                    break;
                case "sleep": p.setColor(DIM); p.setStyle(Paint.Style.STROKE); g.drawCircle(x, y, px(5), p); break;
                default: { // a microphone
                    p.setColor(working ? ROLE : DIM);
                    g.drawRoundRect(x - px(3), y - px(8), x + px(3), y + px(2), px(3), px(3), p);
                    p.setStyle(Paint.Style.STROKE);
                    g.drawArc(x - px(6), y - px(7), x + px(6), y + px(5), 0, 180, false, p);
                    g.drawLine(x, y + px(5), x, y + px(8), p);
                }
            }
        }
    }

    /** From the first of December to the sixth of January, as in hat.tsx. */
    private static boolean festive() {
        java.util.Calendar d = java.util.Calendar.getInstance();
        int m = d.get(java.util.Calendar.MONTH);
        return m == java.util.Calendar.DECEMBER || m == java.util.Calendar.JANUARY && d.get(java.util.Calendar.DAY_OF_MONTH) <= 6;
    }
    /** A Santa hat, tilted over the left corner of the box. The drawing is the one from hat.tsx. */
    private final class Hat extends View {
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final android.graphics.Path red = new android.graphics.Path(), dark = new android.graphics.Path();
        Hat(Context c) {
            super(c);
            red.moveTo(7, 31); red.cubicTo(8, 15, 18, 4, 30, 4); red.rCubicTo(10, 0, 16, 7, 17, 16); red.rCubicTo(-4, -4, -8, -5, -12, -3); red.rCubicTo(3, 4, 4, 9, 4, 14); red.close();
            dark.moveTo(30, 4); dark.rCubicTo(10, 0, 16, 7, 17, 16); dark.rCubicTo(-4, -4, -8, -5, -12, -3); dark.rCubicTo(-1, -5, -3, -9, -5, -13); dark.close();
        }
        @Override
        protected void onDraw(Canvas g) {
            g.scale(px(42) / 52f, px(42) / 52f);
            g.translate(2, 5);
            g.rotate(-12, 26, 21);
            p.setColor(0xffd9333f); g.drawPath(red, p);
            p.setColor(0xffb3202d); g.drawPath(dark, p);
            p.setColor(0xfff6f6f8); g.drawRoundRect(3, 28, 43, 38, 5, 5, p); g.drawCircle(46, 22, 5, p);
        }
    }

    /** Shows where it taps, and what it points at when it explains something. */
    private final class Ring extends View {
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        RectF around = new RectF();
        String label = "";
        final Runnable away = () -> { if (ringAdded) { wm.removeView(this); ringAdded = false; } };
        Ring(Context c) { super(c); }
        @Override
        protected void onDraw(Canvas g) {
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(px(4));
            p.setColor(ROLE);
            p.setShadowLayer(px(4), 0, px(1), Color.BLACK);
            g.drawRoundRect(around, px(14), px(14), p);
            p.clearShadowLayer();
            if (label.isEmpty()) return;
            android.text.TextPaint t = new android.text.TextPaint(Paint.ANTI_ALIAS_FLAG);
            t.setColor(0xff111215);
            t.setTextSize(px(16));
            t.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
            int most = Math.min(getWidth() - px(48), px(300));
            android.text.StaticLayout l = android.text.StaticLayout.Builder.obtain(label, 0, label.length(), t, most).build();
            float w = 0;
            for (int i = 0; i < l.getLineCount(); i++) w = Math.max(w, l.getLineWidth(i));
            float x = Math.max(px(12), Math.min(around.centerX() - w / 2 - px(12), getWidth() - w - px(36))), h = l.getHeight() + px(16);
            float y = around.top - h - px(10) > px(40) ? around.top - h - px(10) : around.bottom + px(10);
            p.setStyle(Paint.Style.FILL);
            g.drawRoundRect(x, y, x + w + px(24), y + h, px(12), px(12), p);
            g.translate(x + px(12), y + px(8));
            l.draw(g);
        }
    }
}
