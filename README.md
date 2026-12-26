# Vesper

**Vesper** is a real-time voice-and-vision Windows desktop AI co-pilot built on a **Windows-optimized [Freefall](https://github.com/walidboulanouar/freefall) engine**—combining Freefall's input/hook/UIA action pipeline, authentic `vendor:model` provider architecture, and low-latency capture/settle stack with **Vesper's Breeze TTS 2 voice** and **Onyx / Midnight Sapphire UI**. You speak (in English or Vietnamese) or type; Vesper sees your screens, understands context and pointer gestures, and operates your mouse and keyboard directly—with its own Midnight Sapphire virtual cursor, mid-sentence streaming execution, and local high-speed reflex loops. (You can rename the assistant anytime by voice, e.g. *"call yourself Thomas"*.)

Vesper does not integrate into apps via private app APIs. To work with desktop apps or browsers, it operates their windows via Windows UI Automation, `PostMessageW`, or `SendInput`. AI model connections match Freefall's architecture: `auto` (picks your configured API key, signed-in **ChatGPT / Codex CLI**, or local **Ollama** vision model, falling back to offline `fake:demo`), **OpenAI Responses**, **OpenRouter**, **Anthropic Claude**, **Gemini**, **DeepSeek**, **Vercel AI Gateway**, and **Ollama / LM Studio / vLLM**.

## Quick Start

### Option 1: One-Click Installer (`VesperSetup.exe` from GitHub Releases)
1. Download `VesperSetup.exe` from the [Releases](https://github.com/NorahWalker/vesper/releases) page.
2. Run `VesperSetup.exe`. It will clone the repository (if needed), create `.venv`, install Python dependencies, and automatically download the local voice and speech-recognition models into `models/` while pairing them with Vesper's bundled voice reference (`vesper/voice/voice.wav`).
3. Sign in to **Codex CLI** (`codex login`) or set an API key (`OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `AI_GATEWAY_API_KEY`), or run a local **Ollama** vision model.
4. Double-click **`Start Vesper.cmd`**.

### Option 2: Manual Setup
1. Create a Python 3.12+ virtual environment and install dependencies:
   ```powershell
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. Run the automated setup script to download voice and ASR models:
   ```powershell
   .venv\Scripts\python setup_vesper.py
   ```
3. Double-click **`Start Vesper.cmd`** (or run **`Check Vesper.cmd`** to run diagnostics).

## Controls

| Input / Action | Effect |
|---|---|
| **Right Ctrl** (tap) or click the orb | Toggle microphone on / off |
| **Ctrl+Alt+E** | Type a command instead of speaking (`Up` recalls previous input) |
| **Esc twice**, middle-click orb, or say `"stop"` | Immediately stop hands, voice, and thinking, and clear queued tasks |
| **Move your physical mouse** | Coexists with Vesper by default (`coexist_mouse = True`) without aborting its task |
| **Drag the orb** | Reposition the orb (saved automatically) |
| **Right-click the orb** | Open context menu and Control Panel |

> Right Ctrl shortcuts (such as `Right Ctrl + C`) continue to work normally.

**Orb Status Colors:**
- Dark blue with muted mic badge: microphone off
- Bright sapphire: listening
- Flowing sapphire ring: thinking
- Violet: deep thinking (stronger model)
- Teal: acting on screen
- Rose: watching your demonstration
- Ice white: speaking
- Amber: error / needs attention

## Capabilities

- **Mid-Sentence Streaming Execution:** Safe leading actions (such as opening an app or scrolling) execute while you are still speaking; the rest of your sentence and follow-up requests stay queued and execute seamlessly.
- **Instant Local Commands (<50 ms):** Open apps, snap windows left/right, scroll, undo/redo, copy/paste, save, take screenshots, zoom, adjust volume/media, or hide/show Vesper's virtual cursor.
- **Point-and-Speak:** While the mic is on, Vesper tracks where your cursor was when you said *"this"*, *"here"*, *"này"*, or *"đây"* (even across secondary monitors) and remembers the last 8 pointed locations.
- **Site-Agnostic Reflex & Fast Play:** Plays 2048, reaction time tests (color-guided or generic flash), aim trainers, sequence memory, and number-order tests locally at high speed—automatically cropping browser navbars/sidebars, recalibrating on theme shifts, and escalating to the Brain if a popup blocks the screen.
- **Closed-Loop Self-Verification:** Detects unexpected error/warning dialogs mid-sequence, verifies click visual impact, self-heals slightly shifted UI controls, and diagnoses root causes instead of repeating failed clicks.
- **Show & Repeat (`demo`):** *"Watch me"* -> perform any workflow -> *"That's it, repeat 5 times"*. Passwords are automatically excluded from recordings.
- **Screen Ink & Watch:** Draw highlights, boxes, arrows, checklists, or labels over any window, or watch for on-screen changes (simple color transitions are checked locally in ~15 ms).

## Smart Speech Discrimination

When the microphone stays open, Vesper distinguishes between speech directed at her versus background conversations, phone calls, reading aloud, or third-person remarks about her:
- Clear commands or sentences calling `"Vesper"` (or whatever custom name you give her) act immediately.
- Clear bystander talk is ignored locally in `<1 ms` (and briefly remembered as context in case you turn to her next).
- Ambiguous utterances are silently evaluated by the Brain without touching the screen; if not for Vesper, she returns `> not for me`.

## Privacy & Architecture

- **Microphone audio never leaves your PC:** Speech recognition (`Qwen3-ASR 1.7B` + `Gipformer 1.5`, with `Whisper` fallback) and voice synthesis (`Breeze TTS 2` with `Kokoro` fallback) run locally.
- **Cloud / model reasoning:** Only transcribed text and screenshots (when visual reasoning is needed) are sent to the configured Freefall provider (or stay 100% local when using Ollama).
- **Anti-cheat safety:** Vesper refuses to send input to anti-cheat protected games (`never_act_in` in `vesper/config.py`) or elevated administrator windows.
