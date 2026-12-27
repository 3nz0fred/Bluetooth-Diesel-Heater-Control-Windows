# Device compatibility implementation plan

Proposed 3.4.0 scope for Windows and Android. Baseline 3.3.0, Windows 05278a9 and Android e5e6d66. Paths below start in the relevant repository. This is a work plan. Check off a task only after independent review.

**Success means** a connected device gets exactly its verified features, the same choices on both platforms, and no unsupported write from any entry point. Opening a saved schedule must never change it. A temporary loss of data must never masquerade as a missing sensor.

## Evidence and decision rules

For every model or variant, record maker app/version, family, board, firmware range if known, feature, prerequisites, read/write status, allowed values, evidence reference, expected UI, permitted actions and test ID. Track manufacturer behaviour, current implementation and physical confirmation separately. Use explicit values for unknown and untested. Count parity by verified feature rows, listing exclusions and unknowns separately. Do not report a percentage without a defined denominator.

Use synthetic fixtures and original descriptions in Git. Keep manufacturer binaries, disassembly, extracts, real identifiers and raw owner logs local. A code path proves what we request. A manufacturer screen proves what it offers. Only a matching hardware observation confirms a physical outcome. Disagreements stay open until resolved.

| Review | Baseline finding and evidence | Decision |
|---|---|---|
| 01 | Windows tests/test_supported_only.py:75 restricted V2.1 fixture advertises thermostat and fan. Both programme starts produced level 10 then power on in a synthetic replay. heater_app/programs.py:115 and Android ProgramEngine.kt:169 request the fixed maximum. | Block incompatible starts before any write. No assumption about heater reaction. |
| 02 | cbff.py:270,332 and Cbff.kt:301,343 use separate mode lists. Synthetic two-slot temperature timers still offered level. tests/test_supported_only.py:91 preserves timer-only Smart. | Verify creation rights per timer format. Never infer them solely from the live mask or from seeing an existing timer. |
| 03 | fdik.py:108 and cronus.py:92 expose no exchanger reading. app.js:1013, DashboardParts.kt:155, LiveDashboard.kt:304 and HistoryScreen.kt:231 render it. | Hide unsupported data everywhere. This describes the decoders, not proof a physical sensor is absent. |
| 04 | timers.js:19 and HeaterTimers.kt:23 reject equality only. Recorded BD39 maker behaviour requires a later stop. | Recheck model and editor version. Restrict new or edited start/end pairs only on confirmed variants. |
| 05 | app.js:1128 and DashboardParts.kt:549 derive prediction bars from an upper bound. | Use actual heating steps, never fan steps. Verify with sparse and non-one-based synthetic ranges. |
| 06 | neo.py:282 sets stop-only while capabilities at 224 still list air features. Some screens already check stop-only. | Reproduce each remaining surface before changing it. Preserve supported Stop. |
| 07 | AlertRules.kt:155–159,208 uses MAX_LEVEL, defined as 10. fdik.py:84 caps at six. | Prefer a confirmed value with timestamp or say the current level is unknown. |
| 08–09 | app.js:1970 and Supported.kt:21 expose setup while offline. Fan opt-in is intentional. | Treat these as product decisions. Preserve setup access and explicit experimentation, with strict defaults. |
| 10 | Protocols, screens and programme engines each decide availability. | Extend existing capabilities and share expectations across platforms. |

## Work order and ownership

Use two inexpensive workers at most in parallel. A owns Windows test fixtures and screen checks. B owns Android equivalents and emulator evidence. The lead owns capability policy, command paths, stop behaviour, conflict resolution, integration and release approval. Swap reviewers after each batch. Workers never approve their own results. Assignments below describe future execution.

### 0. Freeze the baseline — A and B, then lead

- [ ] Record both starting revisions, working trees, upstream differences and test results. Keep unrelated work separate. Inventory controls, presets, notifications, configuration, charts, labels and all command producers.
- [ ] Build one versioned, sanitised fixture matrix with expected outcomes written independently of either implementation. Compare against the existing generated vectors. A Python-to-Kotlin match alone can preserve the same bug twice.
- [ ] Cover AA55/66 plain and encrypted, V2.1 board fallback and explicit masks, Neo air and other types, AirHeaterCC, Hcalory MVP1/1.2/2, HeatGenie, FDIK and Cronus. Include partial identification, unsupported sentinels and an unknown device.

### 1. Programme guard — lead, first merge candidate

- [ ] Reproduce 01 in both engines and through fake transports. Include quick buttons, soot card, auto-start, pre-stop burn, reconnect, restored programmes and direct API calls. Assert zero new heating writes and no programme left active after refusal.
- [ ] Resolve eligible manual heating levels separately from ventilation and boost. Check the full sequence before starting and validate again against the current connection before sending. Test changed capabilities between decision and dispatch.
- [ ] A skipped pre-stop burn must still request supported shutdown promptly. Preserve emergency priority, cooldown, pending stop and valid restoration obligations. No replay to another device. Test link loss during each step, including step-controlled boards.
- [ ] Verify a supported four-, five-, six- and ten-level device reaches its own maximum in simulation. Confirm the final requested state and ordering. Check foreground and background alerts, including missing notification permission.

### 2. Device profile and visibility — lead defines contract, A and B implement

- [ ] Extend Capabilities with reading availability, permitted actions, heating steps, timer policy and per-feature reasons. Resolve static model facts, then discovered options, then temporary conditions. Separate current displayed mode from permission to select it.
- [ ] Unsupported and unidentified options stay hidden. Read-only values have no editor. Supported but stale data gets a stale indication. A valid zero remains valid. A supported sensor silent in standby retains its slot. Temporary command restrictions show a reason where useful.
- [ ] Apply the same result to Glass, Calm, settings, charts, illustration labels, notifications, timer editors and command dispatch. Keep decorative tank and clean burner with tracking off, suppress estimates and alerts, preserve stored values and runtime. Label app estimates separately from measured data.
- [ ] Retain last confirmed layout during a same-device interruption. Cached profiles grant no write permission. Invalidate on identity or variant change. Maintain first-use pairing and incorrect-PIN recovery. Put uncertain fan overrides behind explicit per-device opt-in.

### 3. Timers and variant exceptions — lead verifies, A and B test

- [ ] V2.1 fixtures for no-mode, single and multiple slots, Smart, unknown saved modes, duration versus end time and time increments. Separate view, preserve, edit and create. Preserve unrelated slots exactly or refuse an unsafe rewrite. Never send a timer merely by opening its editor.
- [ ] Compare BD39 08:00–10:00, equal times and 22:00–06:00 with the matching maker version. Repeat against a controller allowing overnight schedules. Avoid a global ban. Verify Neo stop-only, Cronus read-only and HeatGenie fan versus heating steps.
- [ ] Audit remaining maker features per variant, including installer controls, reset, PIN, clock, language, units, tank and pump settings. Document unsupported or unverified writes explicitly in the matrix.

### 4. Acceptance and release — lead

- [ ] Require a failing regression before each fix, a passing rerun, expected versus observed UI, fake transport write counts and order, and revision IDs. Lead replays every high-risk case independently and checks each worker finding at its source. Resolve contradictory evidence before merging.
- [ ] Run Windows pytest including Node-backed checks, Android core and app unit suites, instrumentation, and shared fixture comparisons. Inspect both dashboards, small and wide windows, phone portrait/landscape, large text and foldable layouts. Switch supported → restricted → supported without restarting.
- [ ] Reject any unsupported write, hidden supported Stop, lost existing timer, stale cross-device data or unexplained platform difference. Keep unverified new write paths disabled. Physical checks require a separate owner-operated session. Never connect a test run to the owner's real profile.
- [ ] After release authorisation, update both changelogs and compatibility tables, build revision-stamped Windows portable and installer plus signed Android APK, smoke-test clean install and upgrade from 3.3.0 using demo data. Verify asset signatures where applicable, hashes, tags and remote revisions. Retain previous builds and test data-format rollback before rollout.

**First handoff:** restricted V2.1 fixture, positive six-level control, interrupted shutdown and Smart preservation. Review those four results before widening the implementation. See [future roadmap](../ROADMAP.md).
