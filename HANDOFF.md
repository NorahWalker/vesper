# Developer Handoff: Vesper

Last updated: 2026-12-26. Repository: `https://github.com/NorahWalker/vesper` (private, `main` branch).

This file documents the internal architecture, verified test status, benchmarks, and engineering notes for continuing development on **Vesper**. User-facing instructions are in [README.md](README.md).

## 1. Current Status

- Vesper is fully functional and wired end-to-end with no incomplete work in progress.
- **426 automated tests** in `tests/` (`364` core & Windows Freefall tests + `49` in `tests/test_reflex_suite.py` + `13` in `tests/test_self_correct.py`).
- Real mouse/keyboard integration verified in an isolated test window (`9/9` cases passed).
- Start the app with **`Start Vesper.cmd`** (waits ~10–20s to load models, then tap **Right Ctrl** to toggle mic).

## 2. Core Design Decisions

Keep these invariants unless explicitly changed:

| Topic | Decision |
|---|---|
| Base Architecture | **Windows-optimized Freefall engine** (`walidboulanouar/freefall` input, hook, UIA background, speed stack, and authentic `vendor:model` providers) while preserving Vesper's voice and Onyx UI |
| App Integrations | No direct private APIs into desktop apps; operates their windows via Windows UI Automation (`uia_act.py`), `PostMessageW`, or `SendInput`. AI backends match Freefall: `auto`, `chatgpt`/`codex` (`codex app-server`), `openai` (`/responses`), `openrouter`, `anthropic`, `gemini`, `deepseek`, `vercel`, `ollama`/`lmstudio`/`vllm`, and `fake:demo` |
| Input Modes | `coexist` (virtual cursor + atomic `SendInput` restore), `background` (UIA Invoke/Toggle/Select/Expand/SetValue + `PostMessageW` without moving OS cursor), `drive` (direct physical `SendInput` with modifier-clear guard) |
| Reasoning Models | Default: `auto` (Freefall `first_model.pick()` checks `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `codex login`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`, `AI_GATEWAY_API_KEY`, Ollama vision models, or `fake:demo`); switchable in Control Panel |
| Output Language | User may speak Vietnamese or English; Vesper always speaks English |
| Voice | **Preserved**: Breeze TTS 2 (cloned from `vesper/voice/voice.wav` + `voice.txt`), with Kokoro CPU fallback |
| Mic Hotkey | Right Ctrl to toggle |
| UI Theme | **Preserved**: Onyx / Midnight Sapphire (`#070a12`, `#4c8dff`, `#8fb4ff`, `#46d9c6`) |
| Speed Target | Instant local reaction (<50 ms); active `FrameRing` + 3-tier `ChangeGate` + UIA frame caching + `adaptive_settle` + `first_press` risk prefetch |
| Addressed Speech | Automatic local + Brain discrimination without requiring a wake word on every sentence |
| Project Opening | Open files directly by resolved path (`places.py`), not by browsing file dialogs |
| Games | Never touch anti-cheat games (`never_act_in`); fast local loop only for simple 2D games |

## 3. Architecture Overview

```text
mic -> ears.py (partial_transcribe + final STT) -> hearing.py -> app.py
                                                                   |
     mid-speech safe prefix? -> instant.early_prefix() -> act now  |
                                                                   v
                                  addressed.py: for Vesper? (yes / no / unsure)
                                                                   |
                                  instant.py: local command/game? -> run locally (<50 ms)
                                                                   | no
                                  brain.py -> first_model.pick() -> providers/ (Responses / Codex / SSE)
                                                                   |
                                  live.py: stream steps as written + self-verify
                                       |                           |
                                  ">" lines                   spoken text
                                  acts.py -> inputs.py        tts.py (Breeze / Kokoro)
```

### Module Map

| File | Responsibility |
|---|---|
| `vesper/app.py` | Central coordinator: speech queue, mid-sentence triggers, local fast-paths, Brain turns |
| `vesper/addressed.py` | Local intent discrimination (directed vs bystander vs third-person vs self-talk; adapts dynamically to `assistant_name`) |
| `vesper/instant.py` | Sub-millisecond local command, shortcut, game, and `early_prefix` matching |
| `vesper/prompt.py` | System prompt, UI context formatting, self-verification & error recovery rules |
| `vesper/brain.py`, `vesper/first_model.py`, `vesper/accounts.py` | Authentic Freefall provider router, `vendor:model` auto-selection, Codex/Claude CLI status checks, `ROTATE_TOKENS = 26_000` |
| `vesper/providers/` | Freefall provider adapters (`openai_responses`, `chatgpt` / Codex `app-server`, `gemini`, `anthropic`, `openrouter`, `deepseek`, `vercel`, `openai_compatible`, `fake`), TLS `warm()`, `StreamGuard` |
| `vesper/redact.py` | Secret & API key scrubber for provider errors and logs |
| `vesper/first_press.py` | Local zero-model first-click target predictor & safety risk prefetcher |
| `vesper/live.py` | Streaming step execution, `norm1000` & pixel coordinate support, unexpected-dialog interception, click-change verification |
| `vesper/acts.py` | Action DSL parser (`click`, `press #N`, `focus #N`, `type #N`, `hold`, `release`, `done`), `SAME_LINE_LIMIT` loop breaker, `START_HOLD_S` settle |
| `vesper/tools.py` | Local fast tools (`show`, `read`, `watch`, `play`, `demo`, `follow`, `hard_task`, etc.) |
| `vesper/safety.py` | Confirmation gates for destructive/external actions |
| `vesper/games/` | `play.py` (adaptive play-region detection, `targets`, `reaction`, `sequence`, `numbers`, `2048`), `sight.py`, `solver.py` |
| `vesper/ink.py`, `vesper/glass.py` | Screen-space transparent overlay annotations (excluded from capture) |
| `vesper/cursor.py` | Midnight Sapphire virtual cursor overlay with comet trail and click ripples |
| `vesper/demo.py` | Input recorder/replayer and `Guard` (supports `coexist_mouse`) |
| `vesper/places.py` | Recent projects and files index |
| `vesper/voice/` | `ears.py`, `hearing.py`, `tts.py`, `breeze.py`, `engine.py`, `voice.wav`, `voice.txt` (preserved) |
| `vesper/win/` | `screen.py`, `ring.py` (`ChangeGate` + `FrameRing`), `settle.py` (`adaptive_settle`), `reading.py`, `inputs.py` (`SendInput` + `PostMessageW`), `hook.py` (`WH_KEYBOARD_LL`/`WH_MOUSE_LL`), `uia_act.py`, `pointer.py`, `windows.py`, `rawinput.py` |
| `vesper/ui.py`, `orb.py`, `panel.py`, `theme.py` | PySide6 Midnight Sapphire UI |
| `vesper/config.py` | Settings dataclass and persistent JSON store (`data/`) |
| `setup_vesper.py`, `installer/VesperSetup.cs` | Automated environment & model setup and Windows `.exe` bootstrapper |

## 4. Reference Benchmarks

Measured on reference hardware (RTX 3060 12 GB, Intel i5-13500):

| Task | Latency / Result |
|---|---|
| Instant commands (post-speech) | 0.42–0.64 s |
| Mid-sentence app open (`early_prefix`) | Executes while user is still speaking (320 ms+ cadence) |
| Brain turn (first word) | ~2–3.5 s |
| 2048 (real browser, `play2048.co`) | 197 moves in 30 s |
| Moving targets (300 px/s, real window) | 69 hits, 2 misses in 4 s |
| Numbers 1–25 in order | 25/25 in 2.8 s |

Ears + Breeze TTS 2 require ~7 GB VRAM; when GPU memory is constrained, Vesper automatically falls back to Whisper + Kokoro on CPU.

## 5. Technical Comparison & Limitations

- **Comparison to OpenAI Skydive:** Skydive streams continuous H.264 desktop video and raw audio tokens over WebSockets directly into GPT-6.1 Terra. Vesper uses Freefall's `vendor:model` turn/streaming providers (including OpenAI Responses, locked-down Codex `app-server`, Gemini, Anthropic, OpenRouter, DeepSeek, Vercel, Ollama) and bridges the continuous-perception gap on Windows via streaming partial ASR (`partial_transcribe` every 360 ms), speculative pre-capture (`_look_early`), `FrameRing`/`ChangeGate`, local adaptive vision (`play.py`), and closed-loop verification (`live.py`).
- **Why not full-local VLM on 12 GB VRAM:** Local ASR (`Qwen3-ASR 1.7B`) + `Breeze TTS 2` consume ~7 GB VRAM, leaving ~4.2–5.2 GB free—insufficient for a local VLM to match Gemini Hydrogen/Orchestrator reasoning.
- **No 3D FPS games.**
- **Non-commercial model licenses:** Breeze TTS 2 and Gipformer are licensed for non-commercial use only.

## 6. Testing

Run the full automated suite from the repository root:

```powershell
.venv\Scripts\python -m pytest -q tests
```

| Test File | Count | Coverage |
|---|---|---|
| `tests/test_logic.py`, `test_live.py` | 196 | Patterns, safety, action DSL, ears, permission gate |
| `tests/test_flow.py`, `test_talk.py` | 114 | Queueing, demo, addressed speech, ink, dictation, watch |
| `tests/test_freefall_win.py` | 14 | Windows Freefall input/hook/settle, `vendor:model` providers, `first_model.pick()`, `chatgpt` lockdown |
| `tests/test_games.py` | 40 | Fast-play loops against `tests/arcade.py` |
| `tests/test_reflex_suite.py` | 49 | Reaction tests, `HumanBenchmarkAim`, virtual cursor, mouse coexistence, `early_prefix` |
| `tests/test_self_correct.py` | 13 | Cross-site aim/reaction (dark mode, grid, theme shift, popup, flash), `Live`/`Actor` recovery |

> Note: `test_games.py` and `test_self_correct.py` include real-time physics simulations; if a timing-sensitive assertion flakes under heavy CPU load, re-run when idle.

## 7. Engineering Notes

- **Adding attributes to `Host`:** Tests construct mock hosts via `Host.__new__`. Update `host()` in `tests/test_flow.py` and `tests/test_logic.py` whenever adding new attributes to `Host.__init__`.
- **`hands.begin()` clears the stop flag.** Never stub it out in tests without accounting for stop state.
- **Codex CLI lockdown (`vesper/providers/chatgpt.py`):** Disables `shell_tool`, `web_search`, and all configured MCP servers, exposing only `freefall_commands`.
- **Testing without touching real user data:** Set `VESPER_DATA` environment variable to a temporary directory.
- **Single-instance lock:** Launching a second Vesper instance exits immediately.
- **Capture exclusion:** The orb, screen ink, and virtual cursor use `WDA_EXCLUDEFROMCAPTURE` so screenshots never see them.
