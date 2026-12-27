# OmniHub

One app that puts the AIs you already use to work as a team, and a small helper you can talk to.

[Home page](https://skibitii.github.io/omnihub/) and [privacy policy](https://skibitii.github.io/omnihub/privacy.html)

- **Ask for something and get the finished thing.** An Android app comes out as an APK, a Windows program as an .exe, a website as a folder and a zip. The team plans it, writes it, opens it, tests it and installs it.
- **Bring your own AIs. One is enough.** Sign in with the ChatGPT account you already have, or use Claude, Gemini, OpenRouter, any OpenAI-compatible service, Ollama, LM Studio, or a local model file. If Claude Code or Google Antigravity is installed and signed in, OmniHub finds it.
- **Omni Agent.** A small box on top of your screen. Turn on *Listen to me*, then just talk: "open my calendar", "set a timer for 10 minutes", "beat this game". It answers in text. Give it any name you like and call it with "Hey ...".
  - **Finds its way around.** It works with the real names of buttons and fields in your programs, arranges windows, finds your files, fills in forms, and looks things up on the web without opening a page. "Open my resume", "put Chrome on the left and my notes on the right".
  - **Hands over the big things.** "Make me an app for my recipes and install it" goes to the team. Ask "how far are they?", add a wish, or say "never mind".
  - **Listens properly.** It waits until you have finished your sentence, knows its own voice from the loudspeakers, and while another program uses the microphone it only reacts to its name.
  - **Listens while it works.** Write to any chat while the AIs are busy. They read it and go on, and nothing starts over.
  - **Keeps at it.** "Play this over and over until I say stop": it starts the next round by itself. Your limits still count, see Settings, Limits.
  - **Leaves you alone.** Say "stop listening to me" and it ignores everything until you call its name.
  - **Sees every screen.** It works on the main one and looks at the others: "look at my second screen and draw that in the game".
  - **Draws by hand.** Real curved strokes with colour and shading, not circles and boxes put together.
  - **Answers while it works.** Ask it something in the middle of a task and it answers beside the work. It only stops when you say stop.
  - **Remembers.** It keeps what you tell it, uses it later, and can look up earlier talks. Say "remember that" or "forget that". It is told not to keep passwords or card numbers, and refuses text that looks like one.
  - **Quick without an AI.** Timers, alarms, volume, music, opening apps and pages, and "what time is it" happen at once, also offline. These plain commands are in English.
  - **Hears your PC (Windows).** It can learn a sound from a game and react to it. Teach it each sound once.
  - **Learns routines (Windows).** Show it once, then ask for it by name or let it run at a set time.
  - **Knows your voice (Windows).** It learns your voice when you call it by name, and then ignores other people, the TV, and what your PC plays, including its own voice. You can turn this off. It is a convenience, not a lock.
- **Your own workflows.** Decide who does what, in which order, and where you want to look at it first.

## Install

| Device | File |
| --- | --- |
| Windows 10 or 11, 64-bit | `OmniHub-Setup-….exe` from the [newest release](https://github.com/skibitii/omnihub/releases/latest) |
| Android phone, tablet, Googlebook or Chromebook with Android apps | `OmniHub.apk` from the [newest release](https://github.com/skibitii/omnihub/releases/latest) |

Windows may show "Windows protected your PC", because the installer is not signed with a paid certificate. Android asks once whether it may install apps from this source.

On the first start, OmniHub shows the AIs it found and lets you sign in or add a key. Keys are kept in Windows Credential Manager, or in the Android Keystore on a phone.

### With your ChatGPT account

Press **Continue with ChatGPT**, sign in in your browser, and allow OmniHub to use your plan. No API key is needed, and OmniHub never sees your password. What you do in OmniHub then counts towards your ChatGPT plan. You can see and limit that in ChatGPT under [Settings, Usage](https://chatgpt.com/settings/usage). When the limit is reached, another AI you connected takes over, or OmniHub tells you.

Requests go straight from your device to OpenAI. The sign-in stays on this device; **Sign out** ends it here and at OpenAI. Which plans can be used in other apps is up to OpenAI. OmniHub is not made or endorsed by OpenAI.

## Updates

New versions install by themselves: on Windows when nobody has used the PC for three minutes and no AI is working, or when you quit OmniHub. On Android it happens a few minutes after you leave the app. The first time, and before Android 12, Android asks you to confirm. A small card also lets you update at once. Chats, settings and keys stay. You can turn this off under Settings, General. Versions before 1.4.0 do not have this yet: press **Update** on their card once. OmniHub asks GitHub for the newest version a moment after it starts and every six hours, and sends nothing about you. With *Local only* on, it does not look by itself.

## What works where

| | Windows | Android |
| --- | --- | --- |
| Chats, teams, workflows | yes | yes |
| Make an APK, an .exe or a website | yes | yes (an .exe can be made on a phone, but only opened on Windows) |
| ChatGPT sign-in | yes | yes |
| The same chats and settings on every device | yes | yes |
| Plugins | yes | yes, the ones with a web address |
| Claude Code and Antigravity sign-ins | yes | no, use ChatGPT, a key, OpenRouter, or connect to your PC |
| Voice typing | yes, on the PC itself | yes, with Android's own voice typing |
| Omni Agent | yes | yes, from Android 8. Seeing pictures of the screen needs Android 11 |
| Two windows side by side, by voice | yes | on laptops and other devices with windows, for apps that are not open yet |
| Omni Agent draws, hears the PC's sound, learns routines | yes | no |

Programs made for Windows use Microsoft Edge WebView2, which is part of Windows 11 and nearly every Windows 10.

### Omni Agent on Android

It works in every app, on phones, tablets, and laptops that run Android apps. A small round button stays at the edge of the screen; tap it to write or talk.

Android wants you to switch it on yourself: OmniHub opens the right page, and you turn on **OmniHub helper**. If Android says "Restricted setting", open the app info, tap the three dots, choose **Allow restricted settings** and try again. With Android's Advanced Protection on, it cannot be switched on.

It asks you before it presses a button that sends, buys, calls or deletes. It cannot answer Android's own safety questions, and some screens, such as banking apps, stay hidden from it.

## Your chats on every device

Chats are always saved on the device itself, without an account and without the internet.

Under **Settings, Account and backup** you can sign in with Google. Your chats, memories, team, settings and the list of your plugins are then the same on every phone and computer where you sign in. OmniHub has no server for this: it uses the hidden folder that Google Drive gives each app inside your own account, and can see none of your other files.

Everything is locked on your device before it leaves it (AES-256, with a key made from your passphrase). Neither Google nor the makers of OmniHub can read it. That also means nobody can reset the passphrase: if you forget it, you start over from a device that still has your chats. API keys only come along if you switch that on. Sign-ins with ChatGPT, Claude or plugins never do, and neither does what a device may do without asking.

**Write to your PC from anywhere.** On the PC, turn on **Use this PC from my other devices** on the same page. Then you can choose that PC next to the text box on your phone, Googlebook or another computer. The AIs there do the work, with the files that are there. If they need your yes, the question comes to the device you are on, and an Android app they made can be installed from there. OmniHub has to be running on that PC. If it is off, you can still read the chat, your message is taken back after about a minute, and you can go on without its files on the device you hold. It is off until you turn it on, and the AIs may only do what the Permissions page on that PC allows.

A **backup file**, locked the same way, does this without Google. It opens on Windows and on Android.

## Plugins

Settings, Plugins has more than 50 services to add with one click, such as Notion, Todoist, Linear or Hugging Face. Most open the service's own sign-in page. What your AIs ask a plugin goes to the company behind it. A plugin that sends, deletes or pays asks you first.

## Voice and privacy

On Windows, speech becomes text on your PC. Sound is never saved or sent. On Android, the device's own voice recognition does this; OmniHub tells you whether it stays on the device. The text goes to the AI you chose, just like typing. While Omni Agent uses the screen, screenshots go to that AI too. While listening is on, it hears everyone near the microphone. Turn it off with the round button in the box.

English is built in. 25 European languages are a download of 490 MB under Settings, Voice.

Answers can also be read out loud, always or only while you wear headphones. It uses the voices of your device, or one of two characters made for OmniHub: a British butler AI and a fabulous movie diva. Those need a one-time download of 326 MB, speak English, and run on your PC without the internet.

Omni Agent sends pictures of all your screens to the AI you chose, not only of the one it works on. Close what you want to keep private.

## Staying in charge

- Moving the mouse makes Omni Agent wait. Saying "stop" or pressing Esc twice stops it.
- Risky steps ask first, unless you choose hands-free. Settings, Permissions explains each choice.
- Settings, Limits caps the cost and time of a single task.
- Do not let it play online games against other people. That can get an account banned.

## Build it yourself

Needs Windows, Python 3.12, Node 22 or newer, and for the APK a JDK and the Android build tools.

```powershell
scripts\setup.ps1 -Dev
```

It also fetches the English speech model (111 MB), which is too big for this repository.

| Folder | What is in it |
| --- | --- |
| `backend` | The engine (Python, FastAPI). Tests: `python -m pytest` |
| `frontend` | The interface (React) and the desktop window (Electron). `npm run build`, `npx electron-builder --win` |
| `docs` | The home page and the privacy policy |
| `android` | The Android app and `build.py`, which packs it |

To publish a version: change the number in `frontend/package.json` and `backend/omnihub/__init__.py`, build everything, then run `scripts/release.sh`. Installed apps find it by themselves. All APKs must be signed with the same key, or Android refuses the update.

## Licence

OmniHub is free software under the [GNU AGPL 3.0](LICENSE). You can use, study and change it. Whoever passes on a changed version, or runs one for others over a network, has to share its source under the same licence. The parts listed below keep their own licences.

## Made with

The two characters are blended from the voices of the open Kokoro speech model (Apache-2.0).

Speech: [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0), [Moonshine](https://github.com/moonshine-ai/moonshine) base English (MIT), [Silero VAD](https://github.com/snakers4/silero-vad) (MIT). Telling voices apart: 3D-Speaker CAM++ (Apache-2.0). The optional language download is NVIDIA Parakeet TDT 0.6b v3 (CC BY 4.0). Everything else is listed in `backend/requirements.txt` and `frontend/package.json`.
