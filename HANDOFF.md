# Developer Handoff: Vesper (Emma Walker)

Last updated: 2026-12-26. Repository: `https://github.com/NorahWalker/vesper` (private, `main` branch).

This file documents the internal architecture, verified test status, benchmarks, and engineering notes for continuing development on **Vesper**. User-facing instructions are in [README.md](README.md).

## 1. Current Status

- Vesper is fully functional and wired end-to-end with no incomplete work in progress.
- **412 automated tests** in `tests/` (`350` core tests + `49` in `tests/test_reflex_suite.py` + `13` in `tests/test_self_correct.py`).
- Real mouse/keyboard integration verified in an isolated test window (`9/9` cases passed).
- Start the app with **`Start Vesper.cmd`** (waits ~10–20s to load models, then tap **Right Ctrl** to toggle mic).

## 2. Core Design Decisions

Keep these invariants unless explicitly changed:

| Topic | Decision |
|---|---|
| App Integrations | No direct private APIs into other apps or AIs; Vesper operates their windows like a human. Only backend exception is Google Antigravity |
| Reasoning Models | Default: `gemini-4-hydrogen-low`; hard tasks: `gemini-pro-orchestrator-neon`. Do not swap models silently just for speed |
| Output Language | User may speak Vietnamese or English; Vesper always speaks English |
| Voice | Breeze TTS 2 (cloned from `emma/voice/voice.wav` + `voice.txt`), with Kokoro CPU fallback |
| Mic Hotkey | Right Ctrl to toggle |
| UI Theme | Midnight Sapphire (`#070a12`, `#4c8dff`, `#8fb4ff`, `#46d9c6`) |
| Speed Target | Instant local reaction (<50 ms) for reflexes, commands, and mid-sentence triggers |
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
                                  brain.py -> agy.py (Antigravity CLI) -> Google
                                                                   |
                                  live.py: stream steps as written + self-verify
                                       |                           |
                                  ">" lines                   spoken text
                                  acts.py -> inputs.py        tts.py (Breeze / Kokoro)
```

### Module Map

| File | Responsibility |
|---|---|
| `emma/app.py` | Central coordinator: speech queue, mid-sentence triggers, local fast-paths, Brain turns |
| `emma/addressed.py` | Local intent discrimination (directed vs bystander vs third-person vs self-talk) |
| `emma/instant.py` | Sub-millisecond local command, shortcut, game, and `early_prefix` matching |
| `emma/prompt.py` | System prompt, UI context formatting, self-verification & error recovery rules |
| `emma/brain.py`, `emma/agy.py` | Antigravity ACP client, context rotation (`ROTATE_TOKENS = 26_000`), tool permission gate |
| `emma/live.py` | Streaming step execution, unexpected-dialog interception, click-change verification |
| `emma/acts.py` | Action DSL parser and desktop executor (`_found_again` self-healing) |
| `emma/tools.py`, `emma/toolserver.py` | Local MCP tools (`show`, `read`, `watch`, `play`, `demo`, `follow`, `hard_task`, etc.) |
| `emma/safety.py` | Confirmation gates for destructive/external actions |
| `emma/games/` | `play.py` (adaptive play-region detection, `targets`, `reaction`, `sequence`, `numbers`, `2048`), `sight.py`, `solver.py` |
| `emma/ink.py`, `emma/glass.py` | Screen-space transparent overlay annotations (excluded from capture) |
| `emma/cursor.py` | Midnight Sapphire virtual cursor overlay with comet trail and click ripples |
| `emma/demo.py` | Input recorder/replayer and `Guard` (supports `coexist_mouse`) |
| `emma/places.py` | Recent projects and files index |
| `emma/voice/` | `ears.py`, `hearing.py`, `tts.py`, `breeze.py`, `engine.py`, `voice.wav`, `voice.txt` |
| `emma/win/` | `screen.py`, `reading.py`, `inputs.py`, `pointer.py`, `windows.py`, `rawinput.py` |
| `emma/ui.py`, `orb.py`, `panel.py`, `theme.py` | PySide6 Midnight Sapphire UI |
| `emma/config.py` | Settings dataclass and persistent JSON store (`data/`) |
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

- **Comparison to OpenAI Skydive:** Skydive streams continuous H.264 desktop video and raw audio tokens over WebSockets directly into GPT-6.1 Terra. Antigravity CLI (`agy.exe acp`) operates turn-based text + JPEG prompts without raw video/audio streaming. Vesper bridges this gap via streaming partial ASR (`partial_transcribe` every 360 ms), speculative pre-capture (`_look_early`), local adaptive vision (`play.py`), and closed-loop verification (`live.py`).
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
| `tests/test_games.py` | 40 | Fast-play loops against `tests/arcade.py` |
| `tests/test_reflex_suite.py` | 49 | Reaction tests, `HumanBenchmarkAim`, virtual cursor, mouse coexistence, `early_prefix` |
| `tests/test_self_correct.py` | 13 | Cross-site aim/reaction (dark mode, grid, theme shift, popup, flash), `Live`/`Actor` recovery |

> Note: `test_games.py` and `test_self_correct.py` include real-time physics simulations; if a timing-sensitive assertion flakes under heavy CPU load, re-run when idle.

## 7. Engineering Notes

- **Adding attributes to `Host`:** Tests construct mock hosts via `Host.__new__`. Update `host()` in `tests/test_flow.py` and `tests/test_logic.py` whenever adding new attributes to `Host.__init__`.
- **`hands.begin()` clears the stop flag.** Never stub it out in tests without accounting for stop state.
- **Tool gate (`is_own_tool` in `emma/agy.py`):** Accepts `mcp_pc_*` and `pc` / `pc_<8hex>` only. Do not broaden this filter.
- **Testing without touching real user data:** Set `EMMA_DATA` environment variable to a temporary directory.
- **Single-instance lock:** Launching a second Vesper instance exits immediately.
- **Capture exclusion:** The orb, screen ink, and virtual cursor use `WDA_EXCLUDEFROMCAPTURE` so screenshots never see them.
