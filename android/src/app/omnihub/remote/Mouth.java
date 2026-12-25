package app.omnihub.remote;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioDeviceInfo;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;

/** Reads answers out loud with Android's own voice, for people who switched that on. */
final class Mouth {
    private static TextToSpeech voice;
    private static boolean ready;
    private static String next = "";
    private static float speed = 1;
    private static AudioFocusRequest focus;

    static boolean headphones(Context c) {
        for (AudioDeviceInfo d : c.getSystemService(AudioManager.class).getDevices(AudioManager.GET_DEVICES_OUTPUTS)) switch (d.getType()) {
            case AudioDeviceInfo.TYPE_WIRED_HEADPHONES: case AudioDeviceInfo.TYPE_WIRED_HEADSET: case AudioDeviceInfo.TYPE_USB_HEADSET: case AudioDeviceInfo.TYPE_BLUETOOTH_A2DP:
            case AudioDeviceInfo.TYPE_BLUETOOTH_SCO: case AudioDeviceInfo.TYPE_HEARING_AID: case 26: return true; // 26: Bluetooth LE headset
            default: break;
        }
        return false;
    }

    static void speak(Context c, String text, float rate) {
        next = text;
        speed = rate;
        if (voice != null && ready) { say(c); return; }
        if (voice == null) voice = new TextToSpeech(c.getApplicationContext(), ok -> {
            if (ok != TextToSpeech.SUCCESS) { voice = null; OmniActivity.bar("mute", "This device has no voice to speak with. You can add one in Android's text-to-speech settings."); return; }
            ready = true;
            voice.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build());
            voice.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override public void onStart(String id) {}
                @Override public void onDone(String id) { over(c); }
                @Override public void onStop(String id, boolean cut) { over(c); }
                @Override public void onError(String id) { over(c); }
            });
            say(c);
        });
    }
    private static void say(Context c) {
        if (next.isEmpty()) return;
        String t = next.length() > TextToSpeech.getMaxSpeechInputLength() ? next.substring(0, TextToSpeech.getMaxSpeechInputLength()) : next;
        next = "";
        if (focus == null) focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).build(); // music gets quieter for a moment
        c.getSystemService(AudioManager.class).requestAudioFocus(focus);
        voice.setSpeechRate(speed);
        voice.speak(t, TextToSpeech.QUEUE_FLUSH, new Bundle(), "answer");
    }
    private static void over(Context c) { if (focus != null) c.getSystemService(AudioManager.class).abandonAudioFocusRequest(focus); OmniActivity.bar("spoken", ""); }
    static boolean speaks() { return voice != null && ready && voice.isSpeaking(); }
    static void hush() { next = ""; if (voice != null && ready) voice.stop(); }

    private Mouth() {}
}
