package app.omnihub.remote;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.AudioManager;
import android.media.AudioRecordingConfiguration;
import android.media.MediaRecorder;
import android.media.audiofx.AcousticEchoCanceler;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import java.io.IOException;
import java.io.OutputStream;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.concurrent.LinkedBlockingQueue;

/**
 * Listens without a button. Android's own recognizer beeps and stops after every sentence, so the microphone stays with OmniHub: only when somebody speaks does the
 * sound of that sentence go to the recognizer. Needs Android 13. Older versions listen to one sentence after a tap.
 */
class Ear {
    interface Told { void heard(String kind, String text); void level(float v); }

    private static final int RATE = 16000, FRAME = RATE / 50; // 20 ms
    private final Context c;
    private final Told told;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean on;
    private Thread loop;
    private SpeechRecognizer once;
    private volatile int session;

    Ear(Context c, Told told) { this.c = c; this.told = told; }

    /** "free": just talk. "tap": one sentence after a tap. "none": this device cannot turn speech into text. */
    static String can(Context c) {
        if (!SpeechRecognizer.isRecognitionAvailable(c) && !local(c)) return "none";
        return Build.VERSION.SDK_INT >= 33 ? "free" : "tap";
    }
    /** True when the words are recognized on the device and the sound does not leave it. */
    static boolean local(Context c) { return Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(c); }

    private SpeechRecognizer recognizer() { return local(c) ? SpeechRecognizer.createOnDeviceSpeechRecognizer(c) : SpeechRecognizer.createSpeechRecognizer(c); }
    private static Intent request() {
        return new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true).putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true);
    }

    void start() {
        if (on) return;
        if (c.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) { told.heard("error", "OmniHub may not use the microphone yet."); return; }
        on = true;
        loop = new Thread(this::listen, "ear");
        loop.start();
    }
    void stop() {
        on = false;
        main.post(() -> { if (once != null) { once.destroy(); once = null; } });
    }

    /** Whether another app is using the microphone too, such as a call or a dictation. What is said then is probably meant for that. */
    boolean shared() {
        if (!on) return false;
        for (AudioRecordingConfiguration r : c.getSystemService(AudioManager.class).getActiveRecordingConfigurations()) {
            int from = r.getClientAudioSource();
            if (r.getClientAudioSessionId() != session && (from == MediaRecorder.AudioSource.MIC || from == MediaRecorder.AudioSource.CAMCORDER || from == MediaRecorder.AudioSource.VOICE_RECOGNITION || from == MediaRecorder.AudioSource.VOICE_COMMUNICATION)) return true;
        }
        return false;
    }

    /** One sentence, heard by Android itself. */
    void once() {
        main.post(() -> {
            if (once != null) once.destroy();
            SpeechRecognizer r = once = recognizer();
            r.setRecognitionListener(new Answer(() -> { r.destroy(); if (once == r) once = null; told.heard("off", ""); }));
            r.startListening(request());
        });
    }

    @SuppressLint("MissingPermission")
    private void listen() {
        int size = Math.max(AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT), RATE);
        AudioRecord mic = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, size);
        if (mic.getState() != AudioRecord.STATE_INITIALIZED) { mic.release(); on = false; told.heard("error", "The microphone could not be opened."); return; }
        session = mic.getAudioSessionId();
        AcousticEchoCanceler echo = AcousticEchoCanceler.isAvailable() ? AcousticEchoCanceler.create(session) : null; // so that it does not hear its own voice
        if (echo != null) echo.setEnabled(true);
        ArrayDeque<byte[]> before = new ArrayDeque<>(); // the beginning of a word is over before it counts as speech
        Sentence now = null;
        double floor = 200;
        int loud = 0, quiet = 0, long_ = 0, shown = 0;
        try {
            mic.startRecording();
            while (on) {
                byte[] b = new byte[FRAME * 2];
                int n = mic.read(b, 0, b.length);
                if (n <= 0) throw new IOException("The microphone stopped.");
                double sum = 0;
                for (int i = 0; i + 1 < n; i += 2) { double v = (short) ((b[i] & 0xff) | b[i + 1] << 8); sum += v * v; }
                double rms = Math.sqrt(sum / (n / 2.0));
                boolean voice = rms > Math.max(now == null ? 260 : 180, floor * (now == null ? 3 : 2));
                if (now == null) floor = rms < floor ? floor * 0.9 + rms * 0.1 : floor * 0.995 + rms * 0.005;
                if (++shown % 4 == 0) { float v = (float) Math.min(1, rms / 3500); main.post(() -> told.level(v)); }
                if (now == null) {
                    before.add(b);
                    if (before.size() > 25) before.poll();
                    loud = voice ? loud + 1 : Math.max(0, loud - 1);
                    if (loud < 5) continue;
                    now = new Sentence();
                    for (byte[] x : before) now.sound.add(x);
                    before.clear();
                    loud = quiet = long_ = 0;
                } else {
                    now.sound.add(b);
                    quiet = voice ? 0 : quiet + 1;
                    if (quiet > 40 || ++long_ > 1250) { now.sound.add(new byte[0]); now = null; } // 0.8 seconds of silence, or 25 seconds of talk
                }
            }
        } catch (IOException | IllegalStateException e) {
            if (on) { on = false; told.heard("error", e.getMessage()); }
        } finally {
            if (now != null) now.sound.add(new byte[0]);
            if (echo != null) echo.release();
            mic.release();
        }
    }

    /** One sentence on its way to the recognizer. */
    private final class Sentence {
        final LinkedBlockingQueue<byte[]> sound = new LinkedBlockingQueue<>();
        Sentence() {
            try {
                ParcelFileDescriptor[] pipe = ParcelFileDescriptor.createPipe();
                new Thread(() -> {
                    try (OutputStream out = new ParcelFileDescriptor.AutoCloseOutputStream(pipe[1])) { for (byte[] b; (b = sound.take()).length > 0; ) out.write(b); }
                    catch (IOException | InterruptedException e) { /* the recognizer has heard enough */ }
                }, "sentence").start();
                main.post(() -> {
                    SpeechRecognizer r = recognizer();
                    r.setRecognitionListener(new Answer(() -> { r.destroy(); try { pipe[0].close(); } catch (IOException e) { /* closed already */ } }));
                    r.startListening(request().putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE, pipe[0]).putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, 1)
                        .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_ENCODING, AudioFormat.ENCODING_PCM_16BIT).putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_SAMPLING_RATE, RATE));
                });
            } catch (IOException e) { told.heard("error", "The microphone stopped."); }
        }
    }

    private final class Answer implements RecognitionListener {
        private final Runnable over;
        private boolean done;
        Answer(Runnable over) { this.over = over; }
        private void tell(String kind, Bundle b) {
            ArrayList<String> l = b == null ? null : b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
            String t = l == null || l.isEmpty() ? "" : l.get(0).trim();
            if (!t.isEmpty()) told.heard(kind, t); else if (kind.equals("said")) told.heard("nothing", "");
        }
        private void end() { if (!done) { done = true; main.post(over); } }
        @Override public void onResults(Bundle b) { tell("said", b); end(); }
        @Override public void onPartialResults(Bundle b) { if (!done) tell("partial", b); }
        @Override
        public void onError(int code) {
            boolean nothing = code == SpeechRecognizer.ERROR_NO_MATCH || code == SpeechRecognizer.ERROR_SPEECH_TIMEOUT || code == SpeechRecognizer.ERROR_CLIENT;
            told.heard(nothing ? "nothing" : "error", nothing ? "" : code == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ? "OmniHub may not use the microphone yet."
                : code == SpeechRecognizer.ERROR_NETWORK || code == SpeechRecognizer.ERROR_NETWORK_TIMEOUT || code == SpeechRecognizer.ERROR_SERVER ? "Android's voice recognition needs the internet right now."
                : code == 12 || code == 13 ? "Android has no voice recognition for your language yet. Add the language in Android's voice typing settings." : "Android's voice recognition did not answer (" + code + ").");
            end();
        }
        @Override public void onRmsChanged(float db) { if (once != null) told.level(Math.max(0, Math.min(1, db / 10))); }
        @Override public void onReadyForSpeech(Bundle b) {}
        @Override public void onBeginningOfSpeech() {}
        @Override public void onBufferReceived(byte[] b) {}
        @Override public void onEndOfSpeech() {}
        @Override public void onEvent(int type, Bundle b) {}
    }
}
