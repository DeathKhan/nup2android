# Pokémon Legends: Arceus (`01001F5010DFA000`)

Update 1.1.1 (`v262144`) over the base game, SDK 11.4.0. Game Freak's engine between Pokémon Sword's ([0100ABF008968000](../0100ABF008968000/README.md)) and the Trinity engine of Pokémon Scarlet and Legends: Z-A, on NVN, with Havok physics, Wwise sound and Pia / NPLN networking. Modules `main`, `subsdk0` (the movie module, which the profile does not load: `main` takes nothing from it the host does not supply), `subsdk1` (GLSLC) and `sdk`; the `sdk` build (`b39add63…`) is Kirby and the Forgotten Land's ([01004D300C5AE000](../01004D300C5AE000/README.md)). Started from the provisional profile the NSP script wrote from its survey (`dm/games/profile_guess.py`). Plays on the Mac at 30 fps, as on the Switch, from the first boot to free movement on the Obsidian Fieldlands beach (a short check, below). An unsigned IPA is built (4.2 GB); iOS is untested.

## What it needs

| Setting | Where | Why |
|---|---|---|
| 5 GB block: `mem_reserve 0x140000000`, `mem_alias 0x118000000` (4.38 GB), `sys_resource 0x1000000` | [`game.tsv`](game.tsv) | the NPDM declares 16 MB of system resource (virtual address memory); `nninitStartup` sets a 0.02 GB heap and initializes malloc's StandardAllocator over 32 GB of address space (`main+0x2779d8c`), which the host gives 4.06 GB ([StandardAllocators over 12 to 62 GB of address space](../../../docs/reference/memory.md#standardallocators-over-12-to-62-gb-of-address-space)) |
| Node area cut and 2 MB alignment of large regions (SDK 20's) | `dm/tools/sdk_patches.py` SDK-wide rules, `sdk` build `b39add63…` (Kirby's) | without the alignment the 4.06 GB region goes to the next 1 GB boundary past the node area and does not fit ([1 GB alignment of regions of 1 GB and more](../../../docs/reference/memory.md#1-gb-alignment-of-regions-of-1-gb-and-more)) |
| `dual_want.tsv` | profile | two post-effect pixel shaders are blended with their output 1 as the second source ([A written secondary blend source](../../../docs/reference/rendering.md#a-written-secondary-blend-source-nvn-dual-source-blending)) |
| `depth_mode zero` | `game.tsv` | the game sets the near=0 depth mode, so the pipeline bases made before it runs take the `main0_z` vertex entries |
| `pad_layout full` | `game.tsv` | the 3D gamepad layout: the camera is on the right stick |
| The capture demo's empty result | [`patches.py`](patches.py) `MATCH_CUTS` | a workaround for a null read in the game's own code, whose cause is open: [Crash in the capture demo](#crash-in-the-capture-demo) |
| The render job system's fork/join count as atomic adds | [`patches.py`](patches.py) `MATCH_CUTS` (`join_count`) | a data race in the game's own code that stopped the picture at the idle title on Android: [Title screen freeze](#title-screen-freeze) |
| `fps_target 60` and the frame step stubs | [`game.tsv`](game.tsv), [`patches.py`](patches.py) `FRAME_STEP` | 60 fps (30 on the Switch) with game time at real time: [60 fps](#60-fps) |

No host code keyed to this game.

## Bring-up

- **Resolved: a `Break` in `nninitStartup`** (`Break#1 reason=0` at `sdk+0x39fb54`, from `StandardAllocator::Initialize` at `sdk+0x2f98e4` ← `main+0x2779d8c`). The host's cap lowered the allocator's 32 GB to 4.06 GB, but this `sdk` build aligns a region of 1 GB or more to 1 GB, so the region would have started at alias +1 GB and ended past the 4.38 GB alias region. The SDK-wide node-area patch matched this build (implementation 3), the alignment patch had no implementation for SDK 11.4: its placement helper (`sdk+0x34e1d8`) is the SDK 12.3.9 one with 8 more bytes. It is now the alignment patch's second implementation, and both cuts are registered for this build: a build a profile was brought up on takes only registered cuts, so with this profile in `dm/games` the SDK-wide rules no longer reached it (the `Break` came back once). The region lands at alias +0.06 GB.
- **Resolved: an abort on Metal's compiler queue** a few seconds into the language screen (`[AGX] Failed assertion "error == MTLCompilerErrorNoError"` in `findOrCreateComputeFastClearPipeline`, `MTLCompilerService` crash reports in `AGCLLVMStatelessFragmentObject::buildBlendFactor`), with or without the pipeline prebuild. The pipeline was `ha_post_effects.bnsh` variation 4 (`f4f36a03b0c6691d`): an RGBA16Float target blended with destination factor `SRC1_ALPHA`, the shader writing outputs 0 and 1. A temporary log of each blended attachment in `pso_desc` named it as the last pipeline before the abort. `DM_NVN_DUAL_WANT` then listed a second one, `ff45da02e225f961`, in the first minute.
- `[RED] no render target could get an MTLTexture` once at boot ([Passes with no render target](../../../docs/reference/rendering.md#passes-with-no-render-target)); no other red line on the route below.
- The NSP script's rewrite step was reused after the alignment rule was added: it keyed only the patch files that name one of the modules' builds ([The packing script in detail](../../../docs/development.md#the-packing-script-in-detail)).

## Crash in the capture demo

Open: the cause; the crash is worked around ([GitHub issue #712](https://github.com/seedds/nxnative/issues/712)).

- **Symptom:** `CRASH sig=11 addr=0x118 pc=main+0x16e34fc lr=main+0x16e34ac` on `JobThread2`, x8 = 0, after 37 to 65 minutes of normal play on the Mac, with no `[RED]` line before it. Three reporters; the first lost all three sessions of one day to it. The backtrace is always `main+0x19d244c main+0x1cd25e0 main+0x1cceda8 main+0xace34c main+0x1bd9e9c`, and the last frame takes about 1 ms of GPU time.
- **What the code does:** the capture demo task (`main+0x1ccf1a4`; `bin/demo/graphic/system_resource/capture/ob0201_00/anm/capture_animcfg.tracn`, `ThrowableObject`, `my_poke_ball`) builds a ball object and calls `main+0x19d2368`, which calls `main+0x16e33ec` on a 0x1d0-byte object held at `+0x130` of a 0x2e8-byte owner. That function locks the weak reference at `this+0x88` (`main+0x16e9e98`) and reads `[result + 0x118]` with no check. Two things give a null result: the reference itself is null, or its object is dead. The crash log cannot tell them apart.
- **What was measured:** the object's constructor zeroes `+0x88` (`main+0x18954c4`, frame 4595 on the first load) and the field setup's state 0x18 fills it (`main+0x1877a4c` through `main+0x16dde90`, frame 4648): 53 frames with a null reference in that run. That state runs on whichever thread takes the job: the main thread in that run, `JobThread1` (frame 5548) in another. The part of the task that was read has no check for this. At the crash the main thread and `JobThread1` are parked in the job wait, so nothing else is running on that object at that instant. No host service is on the path.
- **Not established:** which null path the crashes take; whether the owner is rebuilt for each scene (one reporter's single hit was followed by a new scene's textures). The likely reading is an order the game does not enforce between the task's own loading and the field setup, which the host's timing exposes. A fresh save does not reach the path: 9 minutes of the route below never called `main+0x19d2368`.
- **Workaround:** `patches.py` returns the function's empty result (`{0, 0}` through x20) on both null paths, before it takes any reference. All 12 direct reads of the result (the ball's `+0x810`, `main+0x19cbcd0` to `main+0x19d1fac`) null-check it; three other places copy it as a reference (`main+0x19cc230`, `main+0x19d2074`, `main+0x19d257c`), whose users were not followed. The room for the check is two of the function's five identical blocks, so the abort stub stays. It is function-matched on 1.1.1 ([function-matched cuts](../../../docs/reference/rewriter.md#function-matched-cuts-for-unregistered-builds)); other builds are unchecked and get a red line if the function differs.
- **Checked:** the rewriter matches the rule once and writes the five cuts, and the game then boots on the Mac to the field setup with no crash (200 s, on the disk's older shader libraries). The patched function run on the module's own bytes in a small interpreter: both null paths return `{0, 0}` with the stack and callee-saved registers restored, and never reach `main+0x16e34fc`; a live object goes on to `main+0x16e3420` as before. The issue's earlier form of the cuts, with the same effect, ran about 7 hours on the Mac with no crash, and the skip was seen once (id 1, frame 142020, followed by 55 minutes of play). These cuts have not met the path in play, and any visible effect on that one ball is unknown.
- **To settle the cause:** `DM_PROBE=main:16e341c,main:16e3828` on a save with Poké Balls, with `DM_PROBE=main:16dde90` to see the order.

## 60 fps

The game runs at 30 on the Switch. Two things in 1.1.1's `main` hold it there, and the frame step stubs in `patches.py` move both to the host's frame step ([`fps_target`](../README.md), the launcher's **Frame rate**):

- **The present interval.** The start-up code builds the display's settings on the stack and the display setup sets the window's present interval to one word of them + 1 (`main+0x2aa2788`). The word is 1 (`main+0x277d838`): interval 2. The stub makes it 0 when the target is not 0.
- **The frame period.** The game steps its time by a stored period, not by the clock: the frame-time object's constructor (`main+0x277bda4`) stores 33,333,334 ns in four pairs, read through a getter (`main+0x278303c`). With the interval at 1 alone the game ran at double speed. The stub in the getter stores the host's step, the vsyncs the frame stays on screen, times 16,666,667 ns: 1/60 s at 60 fps, 1/30 s when the host holds 30 (target 30, heat, a movie, late frames).
- **Target 0** keeps the game's own interval 2 and period.
- **Constant 1/30 s steps.** Some of the game's code does not read the period: it builds 1/30 s in a register (`mov`, `movk` of `0x3d088889`, 40 places in 1.1.1) and steps by it once a frame, so at 60 fps it ran at double speed while the rest ran at real time. The Poké Ball's throw and the capture sequence played too fast (Odin 3, 2026-11-13). 34 of them load the host's step in seconds instead (state page `+0x2c`, 0 = the game's 1/30): the timers that add it, the thrown objects' velocity × step and the step handed to their update functions, a function that returns it, and an update that takes it unless its object says otherwise. The list is `STEP_30` in `patches.py`, read from the disassembly; the six left alone convert frames and seconds or are defaults stored into objects. **Not checked on a device yet.** Counts of whole frames in the game's data or scripts are not covered.
- **The same step with a sign or a factor, and sequences that count frames.** With the 34 sites in, the throw and the evolution still ran at double speed (Odin 3, 2026-11-13). Two more causes, from the disassembly. (1) The constant also appears as −1/30 (11 places: gravity × −1/30 added to a thrown object's vertical speed, and count-down timers), ±1/15 (3) and 1/60 (1 timer); `STEP_30K` gives them the host's step with that sign and factor. (2) The battle effect sequence player (`main+0x9dc3e0`) and the demo system (evolution, capture, event demos; poll at `main+0x148ff9c`) step one authored 30 fps frame an update. The game counts frames in thousands of places, so these are not rescaled: their stubs mark the state page (`+0x38`) on every update and the host holds 30 fps while marks arrive (log: `frame step: a guest sequence that counts frames plays: 30 fps`), then goes back to 60. **Not checked on a device yet**; if the game stays at 30 fps outside a battle move or a demo, the log line without its `ended` partner says which mark sticks. Not patched: an animation driver that sets a model's frame by `30 / n` an update (`main+0x12d3020`, owner not found) and the seconds × 30 → frames conversions.
- **Checked:** on an AYN Odin 3 (Adreno 830, Android 15, 2026-11-10 and 11) in a fork with the same two period stubs and the interval as a fixed cut: 60 fps in play with the host's line `frame step: game time … (1.000 of real time)`, and 1,800 of 1,800 frames at 60 through a scripted camera pan; the interval cut alone ran at double speed. The rewriter places the three stubs on 1.1.1's `main`. Not run: the Mac and iOS, target 0 and target 30 with the interval read from the state page (this form of the first stub), and movies.
- The Odin held 60 through that pan only with its GPU clock kept up (832 MHz); when frames are late the host's hold steps to 30 and the period follows it.

### Demo timeline

The evolution scene and the other sequence demos (`bin/demo/sequence/*.bseq`) run on a timeline at [demo instance+0x3b0]+0x7ec that counts sixtieths of a second: the demo
instance's update adds 2 to it once an update (main+0x1458424, main+0x145e234, main+0x145e580), the game's assumption of 30 updates a second. At 60 fps every demo played at double
speed. Each add now uses the host's step in sixtieths (patches.py "The demo timeline"). Odin 3, 2026-11-16, the same evolution from a test save: "Do it!" to the "Congratulations"
message 8.3 s at 60 fps before, 15.0 s after, 15.7 s at 30 fps; a recording at 60 fps follows the 30 fps one cut for cut. How it was found, for the next clock: the sequence
player (vtable main+0x411e468) only preloads the commands (main+0x149c3ac with -1); objects found by vtable (demo manager main+0x411e3a8, instance main+0x411cf20, the +0x3b0
object main+0x411de98) were sampled during the scene from the device (`/proc/<pid>/mem`) and a field that moved only during the scene was caught with an arm64 hardware write
watchpoint (ptrace NT_ARM_HW_WATCH), which gave the update code. The 30 fps hold the demo manager's "finished?" poll used to ask for is gone.

### Script clocks

The Lua scripts count frames too. The minigames' script (`field_regident_script.blua`: balloon races, throwing challenges) takes a constant `MiniGameMain.DELTA_TIME` = 1/30 s
off its start countdown and its time limit on every resume of its coroutine, so at 60 fps a race's timer ran at double speed (Odin 3, 2026-11-15). The stub at main+0x1e3e074
resumes that coroutine once per 1/30 s of the host's steps. Open: the other scripts' frame counters (`field_player_script.blua`: the waits and buffers of climbing, talking and
resting, counted in frames; `battle.blua`'s 30 and 60 frame waits) still run twice as fast at 60 fps.

### Camera moves

Scripted camera moves stepped once an update too: the event camera (`Global.GetCameraManager():EventCameraMove(parameter)`, in about 680 event scripts; the script sets
`addRate = 1 / frames` and the camera component adds it to `rate` until 1, main+0x19b2184) and a camera interpolation whose step is a speed per second over 30
(main+0x18e0500). Both steps now are times the host's step in 30 fps frames (patches.py "Camera interpolations", "The event camera's moves"). How they were found: the
Lua binding's names (`addRate`, `EventCameraMove`) lead to the binding table and the setter, which gives the parameter's layout; `[x+a] += [x+a±8]` float updates with a
1.0 near them are the candidates (`ratefind.py` in the 2026-11-16 notes). Checked on the Odin 3 (2026-11-16) for stability only (the test save has no event at hand); the
timing of an event camera move is not measured yet. Left as found: a singleton at main+0x131e248 that moves a few values to their targets in at most 30 updates (a HUD
gauge or counter, by its shape), and two more `+=` sites with a 1.0 near them (main+0x191ec60, main+0x1935968) whose steps' writers were not found.

### Map cursor

The map's cursor moved by the stick times a speed once an update and sped up after 9 updates held (main+0x120f41c): at 60 fps it went twice as far and sped up twice as
soon. Now its speed follows the host's step and its hold counters count 30 fps frames (patches.py "The map's cursor"). Odin 3, 2026-11-16, the cursor's x in screenshots
after 0.2 s and 0.4 s holds of the left stick (a 30 fps frame is 18 px at 30 fps, 9 px at 60):

| hold | 60 fps before | 60 fps after | 30 fps after |
|---|---|---|---|
| 0.2 s | 238 px | 119 px | 110-128 px (123 mean) |
| 0.4 s | | 229 px | 228 px |

How it was found: with the map open, memory was read with the cursor parked left, right and left again (`parkscan.c` drives the stick through /dev/input/event8 between
reads); the floats that went to a fixed value and back were the cursor, and a hardware write watchpoint on it gave its setter (main+0x1212d60) and the update above.

### Timing inventory

A sweep of everything in main that steps by a fixed amount once an update (2026-11-16). `inventory.py` lists the patterns in the code: 4,649 in-place `+1`s, 1,944
`-1`/`subs #1` countdowns, 78 `+2..4`, 45 float steps (by a constant or by another field), 153 time constants (1/30, 1/60, 30.0, 60.0). `timing_inventory.tsv` has the
4,346 of them that are not already patched or plain loops; an audit image (`DM_PLA_COUNTERS=inventory`, `DM_FCOUNT_AUDIT=1` in env.txt) counts each one's hits and the
log says which ran every update (`invreport.py` groups them). A tour on the Odin 3 (title, field, walk, map, satchel, Pokédex, sneaking, a route and a whole battle) saw
125 run every update. Read one by one (the code around each site and every other use of its field) and, where the code could not tell, measured on the device
(a hardware breakpoint at the site for the object and the float operands, then the field sampled every 20 ms at the 30 and 60 fps caps):

- 82 are not time: element counts, append and ring indexes, reference counts, iterator and heap counts, event tallies, layout pens, profiling counters, blend weight
  sums (the animation calls that get a 1.0 step get a blend weight, steady at 1.0 at both rates).
- 8 already step in real time: the animation clock gets the frame period in seconds (0.0167 at 60 fps, 0.0333 at 30), a second animation family gets it in sixtieths
  (1 at 60, 2 at 30), and a few accumulators add a clock delta.
- 26 count updates and now step in real time (`timing_fixes.tsv`, patches.py "Timing fixes"): countdowns and lifetimes (a timed request manager's entries and
  four countdowns, battle state machine countdowns, a 1800-update periodic action, a throttled poll), two decays and a sway/pulse phase with its period-to-updates
  constants. Integer ones add the 30 fps tick (state page +0x214) for the 1; float steps are times the step in 30 fps frames (+0x218); a 30.0 that turns seconds into
  updates is 30 over that factor (+0x21c). hle_fcount.c writes the three every present. At 30 fps all three are the game's own values.

Measured after, at 60 fps: the converted counters move 30 times a second (the periodic action's counter 30.0/s, the manager's countdowns 29.7 and 30.0/s), the same as
at 30 fps; the tour runs to the battle's end at 60 fps.

Second round (2026-11-16, a copy of a later save): riding Wyrdeer (dash, jump), fast travel, a camp research report with its count-up screens, a story cutscene
in Jubilife Village, walking the village, an interior and Galaxy Hall added 41 sites that run every update: 33 reference counts, stack and ring counts, buffer indexes and
the like; 2 already real time (a field ride accumulator that adds 0.0167 at 60 fps and 0.0333 at 30; a seconds clock in main+0x1e82900 that loses 1.00 a second at 60 fps,
which also settles that function's two earlier unsure sites); 8 per-update and now converted: the ride/field update's cooldowns and countdowns (main+0x2537b48,
main+0x251880c and its twin) and a decay that loses 0.2 an update at both caps (main+0x1936d8c). One of the countdowns acts when it reaches exactly 0 and skips below 0
(main+0x2537ebc): a frame with no tick there takes the skip path (`tickskip` rows), else a count sitting at 0 would act on every 60 fps frame.
Not reachable from either save: swimming and climbing (the rides come later in the story); a capture that holds (the shake sequence is on the demo timeline, already
real time).

Left open: two seconds-to-frames conversions whose consumers were not found (main+0x1820ea8, main+0x29b2d48: converting them without the counter that spends the
frames could double the fix), a counter compared with a computed threshold (main+0x2d7e2d0, maybe already rate-aware), an updates-in-state counter that runs off the
present's cadence (main+0x27e3740: the tick reaches it irregularly, so it stays as it was), the HUD gauge singleton (main+0x131e248), and anything that only runs in
scenes the tour did not reach (riding, captures that hold, climbing, swimming, villages, scripted events). The audit image covers those: play with it and run
`invreport.py` on the log.

### Lua scripts

The player script (`bin/haxe/release/field/field_player_script.blua`, Lua 5.3 bytecode from Haxe) counts 30 fps frames in fields it steps by 1 once an update and
compares with whole frames: climbing buffers and push frames, talk waits, idle looks and sleeps, turn delays, the swim counter, state timers (34 sites in 18 functions).
`patch_player_script.py` rewrites each `field = field ± 1` that is written back to the same field to add a constant of the function's own instead, the float
1.0000000000000002 (bits 0x3ff0000000000001). The patched arithmetic rounds this marker down to an exact quarter before use; `dm/host/hle_luastep.c` finds those constants in guest memory once the game has loaded the script (into 8 Lua states on the
Odin 3: 144 constants) and keeps them at the host's step in 30 fps frames (0.5 at 60 fps, 1 at 30). Every read of those fields only compares them (`<`, `<=`, `==` with
whole numbers), resets or steps them: none is a table key, a bitwise operand or a native call's argument (`uses.py`, 2026-11-16). Event
counters stay (`m_attackCount`, `m_Life`, `m_talkMotionControlCount`); in the other 798 scripts the only `x = x + 1` writes are Haxe arrays growing (`length`), and their
waits are the engine's (`FadeWait`, `FObjMotionWait`, `MsgKeyWait`, `EvCameraMoveWait`).

The patched script is game data, so it is not in the repository: make it from the game's RomFS and include it in merged RomFS or an overlay folder that `DM_ROMFS_OVERLAY` names:

    python3 patch_player_script.py <RomFS>/bin/haxe/release/field/field_player_script.blua <overlay>/bin/haxe/release/field/field_player_script.blua

On the Odin 3 the overlay is `/sdcard/Android/data/org.nx2a.plarceus/files/overlay` (env.txt: `DM_ROMFS_OVERLAY=` that folder). Without the overlay, or with
`DM_LUA_STEP=0`, the script counts as on the Switch. The log says `[lua] script frame-step constants: N new, …` once they are found.

**Collection timing regression (2026-11-17, fixed):** the merged definitive package did not trigger the host's overlay-only Lua discovery callback. The marker stayed slightly above 1, so `BallOutLandmarkState.PreUpdate` missed its exact frame-1 attack, rock hit, pickup and return events. The unmodified shipping bytecode reproduces this in Lua 5.3 with mocked native components, on a shared buddy path independent of mounted input. Successful read-only path resolution now triggers discovery for merged RomFS too. The script normalizes the marker before every counter operation, making startup and `DM_LUA_STEP=0` exactly 1; the landmark state's five one-shot events use threshold crossing so mixed 60/30 fps steps cannot skip them. The existing Wyrdeer throw and sprint prototypes remain byte-identical. Actual-bytecode collection tests cover the undiscovered marker, 0.5/0.75/1/4-frame steps and mixed 60/30 updates. On Odin 3, the full v17 package passed all 19,122 installed payload hashes. A disposable copy of the current user save produced a broken ore deposit, two Iron Chunks, two Black Tumblestones, experience and automatic return on foot at 60 fps; the host logged all 144 constants discovered from merged RomFS. The user then played on the same candidate and confirmed the fix worked. Further scripted mounted/recall checks were stopped when concurrent user input was observed; they are not claimed as automated coverage.

### Frame counters

Finding what still counts frames, and converting it without lowering the frame rate (`dm/host/hle_fcount.c`, patches.py "Frame counters"). `frame_counters.tsv` lists every
in-place increment of a 32-bit member in 1.1.1's main (4,507 rows; stack slots, x16 / x17 users and atomic sequences left out) and every float member stepped in place by an
fadd (388 rows); the row number is the slot. An audit build (`DM_PLA_COUNTERS=audit` when main is patched) stubs them all, and with `DM_FCOUNT_AUDIT=1` the log names, every
300 presents, the slots that ran in nearly every update ("[fcount] ... started / stopped"): play the scene in question and read which counters it runs. A slot listed in the
file `DM_FCOUNT_ON` names adds the host's tick (1 once per 1/30 s stepped) instead of 1, so it counts 30 fps frames at any rate; the file is read again when it changes, so
slots can be tried while the game runs. A shipping build stubs only the rows in `frame_counters_on.tsv` (none yet). Float rows only count hits so far.
Not every row is a frame counter (the same code counts items and indexes lists): convert from the audit's list, never the whole table. A static pass (classify.py, kept with the session's tools) rules out 2,700 rows that cannot be a frame clock: increments in loops, appends
(the count indexes the array it grows), array indexes and atomic counts; the audit stubs the other 2,195 (`frame_counters_audit.tsv`). The same pass cannot confirm a frame
counter: of the rows it scored highest, the ones read by hand were retry limits, step counters and slot counts. Only the audit decides.

## Power

Odin 3, 2026-11-16: battery current x voltage averaged over 45 s (on battery, brightness at full, 1080p), the player standing at the Fieldlands Camp on the same save,
each run from a cool start (`pw.sh`, `pwrun.sh` in the 2026-11-16 notes). The device idles at 1.5 W.

| driver | GPU clock floor | power | GPU time a frame | GPU clock | held 60 fps |
|---|---|---|---|---|---|
| Qualcomm 512.800 | 1100 MHz (menu 100 %) | 11.2-12.8 W | 11.9 ms | 1100 MHz | yes |
| Qualcomm 512.800 | 832 MHz (75 %) | 12.3 W | 14.4 ms | 832 MHz | no (411 resyncs, CPU zone 103 °C) |
| Qualcomm 512.800 | none | 6.3 W | 25.1 ms | 443 MHz | no: 30 fps |
| Qualcomm 512.800, 30 fps cap | 1100 MHz | 7.2-7.4 W | 11.9 ms | 1100 MHz | 30 |
| our Turnip (Mesa 26.99, out-dynslot) | 1100 MHz | 11.0 W | 9.9 ms | 1100 MHz | yes |
| our Turnip | 832 MHz | 9.3 W | 11.6 ms | 832 MHz | yes |
| our Turnip | none | 5.9 W | 26.2 ms | 343 MHz | no: 30 fps |
| our Turnip | follows the load | 8.9 W here, 7.8 W in the open field | 11.4 ms | 734-900 MHz | yes |

So on this game Turnip does the same frame in 17 % less GPU time than the device's driver, which is what lets a lower clock hold 60 fps; with no floor the governor
parks low under either driver and the frame step settles at 30. The floor that follows the load (`DM_GPU_FLOOR_AUTO=1`, front_android.c floor_auto) took 8 steps up
and 13 down over a tour of the field, map, menus and a battle, with 60 fps throughout (10,800 frames, 1 shown late). Two faults found on the way, both in the floor's
own code and fixed with it: the call that starts the watcher never came back, so the floor thread hung for the whole game (no restore in the background, menu choices
not applied); and a game started again within 2 s of being killed took the killed game's floor for the device's own, which left the Odin at 1100 MHz at the launcher.

Every figure in the table has a fault of the same day's Lua work in it: the thread that looks for the patched script's constants read all of guest memory over and
over, 98 % of a core for the whole game (a CPU profile of the busiest thread showed it: two thirds in the kernel's read of /proc/self/mem). It now looks only after the
game looks the script up in the overlay, and only at memory that has pages (hle_luastep.c: 0.5-1.2 s a look, was 18 s). With that gone, the same scene and method:

| driver | GPU clock floor | power | app CPU | hottest CPU zone |
|---|---|---|---|---|
| Qualcomm 512.800 | 1100 MHz | 9.8 W | 93 % of a core | 74 °C |
| our Turnip | follows the load | 7.2-7.7 W | 74 % of a core | 63-72 °C |

Where a frame's GPU time goes on Turnip (MESA_GPU_TRACES=print, `utframe.py`; the camp, 1080p, about 12 ms with the trace on): the shadow mask (ha_receive_shadow, one
full-screen draw) 2.5-2.7 ms and the lighting (ha_light, three full-screen draws) 2.5-2.7 ms; 75 passes of 64x64 with six r16f targets and one draw each 1.3-1.4 ms; the
scene's geometry (174 draws) 0.7 ms; the rest (shadow maps, bloom chain, exposure, UI, the present blit) about 4.5 ms. The shadow shader reads 52 texels a pixel (33
samples, 19 fetches): that is the game's own cost. The translator's render-scale helpers (38 calls a pixel there; the host's scales are always 1.0) cost nothing
measurable: with the three shaders patched to return at once (`noscale.py`, DM_VK_SPV_DIR) the passes took 2.51 and 2.65 ms for 2.48 and 2.47.

### Rewritten shaders

`DM_VK_SPV_REPLACE=<dir>` (gfx_vk_shader.c) takes `<dir>/<key>.spv` for a shader's code under every variant. One so far, the shadow mask (ha_receive_shadow, FS
3be95ee5087724c5): its 16-tap branch samples 4 taps first and the other 12 only where those four comparisons differ (`adapt_shadow.py`, on the GLSL spirv-cross makes
of the code `DM_VK_SPV_DUMP_DIR` writes; glslangValidator -V compiles it). Odin 3, 2026-11-16, the camp: the pass 2.6 ms to 1.75 ms, the load-following floor one clock
lower (734 MHz for 832); the same view side by side shows no difference in the shadows, nor does a walk into the plains. Pixels at a shadow's edge whose four first taps
agree while others would not can differ: not pixel-identical. The 3x3 branch (cascades 2 and 3) is as the game's. The .spv is game code and is not in the repository:
it is made on the porter's machine and put in the app's files (`spv-replace/`, env.txt `DM_VK_SPV_REPLACE`). Power not measured (the device was on the charger).

## Throwing from Wyrdeer

The game lets the player throw from Basculegion's back only; on Wyrdeer the item bar greys and nothing can be thrown (players asked for it at release). The port allows
it on Wyrdeer too (James, 2026-11-16), with the game's own throw logic, aim camera and seated throw animation. Two parts:

- main (patches.py "Throwing from Wyrdeer's back"): when a ride starts, main+0x25bddfc compares the ride's type with 2 (Basculegion) and for any other sets bit 0 of
  the item bar's disable flags (ItemChangeView +0x708). The bar then reports nothing selected (main+0x247cf08) and the thrower component drops what it holds every
  update (main+0x1a8c4d4, the predicate main+0x1a8d454). Wyrdeer's type is 0 (read at a mount); it now passes with 2.
- the player script (`patch_ride_throw.py`, applied after `patch_player_script.py`, into the same RomFS overlay): the shared throw control
  (`state.throw_sub.ThrowControl`) only runs for a state that feeds it each update. The player's states and Basculegion's wrapper do
  (`UpdateInput(inputInfo)`, `PreUpdate(8, context.playerStateContext)`); Wyrdeer's wrapper (dispatch on `m_rideOdosisiStateId`) did not. It now does, with the
  player's context the control kept from the last update on foot (`m_Impl.m_StateContext`: Wyrdeer's own context is another class, without the audio, status and
  thrower components the control asks for), and only while a throw is wanted or under way (button held or pressed, aim camera up, phase not idle, then 90 updates
  more): fed every update, the idle control set the rider's stance each frame and the rider looked down while Wyrdeer walked; cut off at once, the aim camera
  stayed at the rider's shoulder.

James's 90-update keep-feeding window is frame-counted: 1.5 seconds at 60 fps and 3 seconds at 30 fps. This harmless grace period is intentional and unchanged.

The moving throw pose is corrected (2026-11-16). The ride animator copies its `move_front` and `move_left` values into the player's animator at
main+0x251a668 and main+0x251a770. With the port-enabled `set_throwing_stance`, those locomotion values select an on-foot strafe blend, tipping the seated torso
sideways while the arm holds the ball. The rider-copy trace showed `move_front` values 0.5, 0.4375, down to 0.0625 while movement settled; an at-rest graph
probe read front/left 0.0. Disabling the throwing stance hid the pose but removed the raised arm and still tipped the torso on release; that workaround is removed.

`ThrowAnim:SetThrowStance(true)` now clears the player's two locomotion parameters during a Wyrdeer throw, keeping the stance and its release events. This covers
starting an aim after the mount already reaches a steady speed. Native hooks at those two copy sites prevent subsequent mount updates from restoring the inputs;
they require mounted `PlayerAnimationController +0x1230`, ride type `+0x1234 == 0`, and the actual graph's throwing stance. The native getter main+0x195c060
reads that bool through the key at `+0xea0` (0 missing, 1 false, 0x101 true). Do not use cached `+0xf18`: Lua writes the parameter list directly and bypasses
native SetThrowStance. The mount's own locomotion values are unchanged.

Upper-body aiming follows Basculegion's yaw/pitch calculation, using `ThrowControl.m_Impl.m_ThrowAnim.m_Anicon` and the cached throw camera's transform.
Wyrdeer's context has no `__haxe_export_GetPlayerAnimation` or `GetCameraForward` (those belong to Basculegion); calling them raised a silently swallowed Lua
error. The earlier bytecode also kept vectors above Lua CALL bases, where callees overwrote them, and reversed both yaw comparisons. Persistent values now stay
below subsequent calls. The Wyrdeer-only mark is cleared after a protected PreUpdate even if it errors, so it cannot leak into an on-foot throw.

Validated with recorded forward-moving holds/releases and standing throws on dry land, and James confirmed the moving pose on the Odin. The actual generated
Lua 5.3 bytecode passes 13 harness cases with the game's vector helpers, including left/right/up aim, absent context, on-foot behavior and exception cleanup.

Checked on the Odin 3 (2026-11-16) on a copy of James's save: ZR on Wyrdeer aims, the release throws Quilava at an ore deposit (Iron Chunks collected) and a Poké
Ball (33 to 32), the bar is live, the camera returns, riding on is normal. Not checked: a battle started from the saddle, throws while Wyrdeer dashes or jumps,
the other rides (unchanged: Ursaluna, Sneasler and Braviary still disable the bar). How the gates were found without a debugger: the wrapper runs under pcall, so
errors vanish; marks and the error text were stored in the module table and found by scanning the game's memory (`dbgscan`, `strscan`), the native side by
hardware breakpoints and watchpoints on the thrower's slots and the bar's flags.

## Lost satchels

On a Switch the items dropped at a faint go to the Lost & Found server; another player finds the satchel in their own game and the server marks the drop as returned, and
only then does the Lost & Found menu hand the items back. A port has no server: the drop stayed in the save as "dropped" and the items were gone. Now (`dm/host/hle_satchel.c`,
patches.py "own lost satchel"):

- The host enters each drop into the save's own table of satchels to find (5 areas x 4 slots), at the drop's recorded place and under the player's name, marked as a satchel
  the game made up so nothing is sent to the server. It uses only a slot that is free and has no next satchel of the game's: when the game rotates its satchels (at an
  area's load) a slot with a next one is taken over, and a copy there was lost (2026-11-15).
- A drop made while the game runs (a faint) is placed in the field at once: the host asks for it at the state page +0x238, and the scene update runs the field's satchel
  spawner (main+0x1e787cc, whose object the field setup's call at main+0x18791d0 leaves at +0x230) with a filter in it that keeps only that satchel. Without this the field
  showed the satchel on the map but placed it only at the area's next load (the player had to go to the village and back).
- Picking the satchel up puts the dropped items straight back (the stub after the pickup at main+0x13689a4): each stack into the satchel when it fits (the satchel block,
  save +0x280; main+0xfdb41c / main+0xfdb1d8, as a field pickup), else into item storage (save +0x238, main+0x101e0d0: where the Lost & Found menu puts returned items, seen
  in a running save on 2026-11-15), then the drop is taken back by id (main+0x2689a9c), and the copy leaves the table. The host gives every drop an id of its own (offline most have 0, and the menu takes drops
  back by id) and the copy carries it at +0xc.
- Copies are found again by "own-satchel-<time stamp>": a new faint shifts the drop records.

`DM_OWN_SATCHEL=0` turns it off. Layouts in the file's header. Checked on the Odin 3 (2026-11-15) for the earlier form: the copy appeared after an area load, the pickup
marked the drop returned and the menu handed the items back, twice. The instant placement and the pickup's items into the bag (2026-11-16) are not checked on a device yet.

## Title screen freeze

Resolved (a workaround in the game's code, whose race is the cause; 2026-11-14).

- **Symptom:** on a OnePlus Pad 3 (Adreno 830) at the 60 fps default, the idle "Press A" title stops 35 to 65 s after the start in some starts, before any input: no frames, sound goes on, no `[RED]` line, the frame step at hold 1 to the last trace row. A check on 2026-11-13 saw it in 2 of the 6 starts of v0.8.10 (a72a85c5; one with `DM_VK_SLOT0_FILL=0`, so not #482) and 0 of one start each on two older builds; on 2026-11-14, 1 of 20 starts of the same code.
- **What the thread dump shows** (`DM_CTL` `dump` at the freeze, twice, 16 s apart, with no CPU time or SVC moving in between): every guest thread in a condition wait with its mutex free, and the NVN queue replay, the completion thread and the present path idle. `RenderWorker` (priority 40, core 0) waits in the fork/join at `main+0x2ac2c98` for the join's count to be 1; the count (`+0x138` of the join, the word 8 bytes past the mutex word it waits on) is 0 and its done flag 0. `JobThread1`, which handed it the job, waits for that flag (`main+0x2ac1b10`); the main thread and `JobThread2` wait in the job system behind it (`main+0x296d9a4`).
- **Cause:** the render job system's fork/join, in the game's code. The dispatcher sets the count to 1 under the join's mutex and hands the leader job to core 0's render worker. The leader counts each of its two helper jobs (the other cores' render workers) with a plain `ldr` / `add` / `str` outside the mutex, then does its share and waits under the mutex for the count to come back to 1; each helper subtracts one under the mutex when its share is done, and the leader's own last subtraction brings it to 0 for the next dispatch. A helper's subtraction that lands between the leader's load and store of its second count loses one of the two updates: the count ends at 0 (the leader's add lost, as in the dump) or 2, and the leader never sees 1. On the Switch a woken helper starts only after the leader's unlock SVC and a wake on another core, while the leader's count is a few instructions after that SVC; on the host every guest thread is a host thread that can be preempted, moved or held by a page fault between any two instructions. Which of these opens the window on the Pad 3 was not measured.
- **Workaround:** `patches.py` `join_count` makes each of the seven updates (the four counts and the leader's last subtraction in `main+0x2ac2460`, the subtraction in each helper, `main+0x2ac2f64` and `main+0x2ac3038`) one `stadd` of +1 or −1 to the word ([A fork/join count updated outside its mutex loses an update](../../../docs/reference/threads.md#a-forkjoin-count-updated-outside-its-mutex-loses-an-update)). Function-matched, three functions that apply together; other builds are unchecked.
- **Checked** on the Pad 3, the same host (a72a85c5 with a thread-dump diagnostic) and game files, only `main`'s rewrite swapped, idle at the title with no input:

  | `main` | Setting | Starts | Froze |
  |---|---|---|---|
  | a72a85c5's rewrite | the 60 fps default, 90 s idle | 20 | 1 (about 62 s after the start, the dump above) |
  | with the cuts | the 60 fps default, 90 s idle | 20 | 0 |
  | a72a85c5's rewrite | `DM_FPS_TARGET=0` (the game's own interval 2, 30 fps, as before #330), 125 s idle | 12 | 0 |
  | a72a85c5's rewrite / with the cuts | four busy shell loops beside the game, 300 s idle | 2 / 2 | 0 / 0 |
  | a72a85c5's rewrite + a ~1 ms spin inside the leader's second count (diagnostic) | the 60 fps default | 4 | 4, at the first frame: the same wait, the count **2** in the three dumped (the helper's subtraction lost) |
  | with the cuts + the same spin before the `stadd` | the 60 fps default | 6 | 0, the title at 60 (frame time p50 16.69 ms) |

  The natural rate on these starts was too low for the first two rows alone to tell the cuts from chance; the spin makes the race happen at every start without them and never with them. With the cuts every title start of the table held one vsync to its last frame-step row.
- **Frame rate with the cuts** (one start each, from a save: A at the title, then 150 s with no input): the title held 60 in every start above. On the beach both rewrites held 60, the last 1,800 frames all at hold 1 (frame time p50 16.7 ms, game time 1.000 of real time). In Jubilife at night both stepped to hold 2 (90% and 87% of the last 1,800 frames, the rest at 3), with a frame time p50 of 35.3 and 36.2 ms. The cuts change no frame rate.

## Performance and memory

- On the Mac (M6): 30 fps as on the Switch (`power` lines: 30.0 fps, CPU 0.64 W, about 20% of a core), with long frames of 100–260 ms where new pipelines are first built (that run's archive was made for the near=−w depth mode, before `depth_mode zero`; the Mac build from this profile makes the near=0 bases, not measured on the route since). Resident memory 2.7 GB and 1.46 GB of Metal allocations on the beach after 7.5 minutes.

## Files and shaders

- RomFS 6.0 GB, 19,101 files: effects (`bin/effect`, 2.5 GB), 678 GFPAK archives under `bin/archive` (1.6 GB, every entry Oodle Kraken: [Oodle entries of GFPAK archives](../../../docs/reference/shaders.md#oodle-entries-of-gfpak-archives)), Wwise banks (`bin/sound/NX64/wwise/bank/Default.pck` is the `romfs_marker`), message tables, compiled scripts (`bin/haxe`, `.blua`), and Trinity-style model files (`.trmdl`, `.trmsh`, `.trmtr`). The game probes `arc/data.trpfd` and `arc/data.trfmd` (Trinity's pack index), which it does not ship.
- Shaders: 12,851, by where each first appears: 11,352 in the effects' particle files (`.ptcl`), 1,386 in the loose BNSH files of `system_resource/gfx2/shader` (materials, terrain, water, grass, lighting, shadows, post effects), 73 in the GFPAKs, 40 in `main`. 6,156 pixel shaders, 5,474 of them write exactly colours 0 and 1.

## Mac routes

- The work folder's `run/boot.sh <log> [secs] VAR=value…` runs `build/plahost` (a renamed copy of the host) on the NSP script's build, RomFS image and shader libraries; `run/ctl.sh` and `run/step.sh <shot> [wait] <presses…>` are Sword's (presses through `DM_CTL`, screenshots of the next frame). Run headless.
- From a fresh save (`DM_KBD=<name>` answers the name): A at the language screen (about 70 s after start with the archive opening and the first shaders), A presses through Arceus's questions and the name, the fall through the rift, waking on the beach, Professor Laventon and the three Pokémon, then the player walks (`LUp`, `LRight`).
- The route checked on the Mac: language, name, the opening, the beach with Laventon, Cyndaquil, Rowlet and Oshawott, and a walk through the grass toward the first marker. The game had not saved yet, so there is no reference save.

## Found on this game

General changes first needed here; each applies to every game:

- **Profile-opted sprint preferences in the Android pause menu**, persisted per app and exposed through shared state without a title-ID check: [Opt-in sprint preference](../../../docs/reference/services.md#opt-in-sprint-preference-in-the-android-pause-menu).
- **Function-matched cuts take branches inside the matched function, and read the trap word `0xe7ffdefe`** (`nso_match.py`): [Function-matched cuts](../../../docs/reference/rewriter.md#function-matched-cuts-for-unregistered-builds).
- **The node area and 32 MB region alignment cuts of `sdk` `b39add63…`, and the SDK 11.4.0 implementation of the SDK-wide alignment patch** (`sdk_patches.py` `MATCH_CUTS`; the build's row was removed on 2026-10-29, as the rules give the same cuts): [1 GB alignment of regions of 1 GB and more](../../../docs/reference/memory.md#1-gb-alignment-of-regions-of-1-gb-and-more).
- **Dual-source blending for NVN shaders** (`dmsh_entry.py` `fs_dual`, `main0_d`, the profile's `dual_want.tsv`, `DM_NVN_DUAL_WANT`; `pso_desc` `pso_reads_src1`): [A written secondary blend source (NVN dual-source blending)](../../../docs/reference/rendering.md#a-written-secondary-blend-source-nvn-dual-source-blending).
- **The NSP script's rewrite key always covers `sdk_patches.py`** (`patch_files`): [The packing script in detail](../../../docs/development.md#the-packing-script-in-detail).


## Definitive Edition

Arceus **1.1.1 only** (title version `262144`, main build ID `aee8f150dda1b5a838806e1a5ea6827a`), Android/Odin 3 (2026-11-16). The existing 60 fps timing, self-satchel recovery and moving Wyrdeer throw corrections remain included. The builder verifies the timing/Wyrdeer player overlay before applying sprint changes, then verifies the final composed overlay. New features are implemented; their remaining device checks are listed below.

- [Cutscene gates](cutscene_patches.py) enable the existing movie skip prompt: Plus opens it, X confirms, B or Plus cancels. The title screen's background demo (sd9010_title, behind "Press A") is excluded: Plus there does nothing. Scripted scenes use their existing skip path, but only for a held Plus: while a skippable event runs, the Android port shows "+ Hold to skip" in the bottom right corner and the ring around the + fills while Plus is held; a full second skips, letting go earlier empties it, and a tap never skips ([hle_holdskip.c](../../host/hle_holdskip.c), drawn by gfx_vk_present.c `ov_skip`). Plus keeps its own meaning everywhere else. A host without the prompt falls back to the old single press. [Event overlays](patch_event_skip.py) enable 799 story/request/opening event entries, including reports and wisp events, while retaining quest updates and other script side effects. Skipping pauses for explicit choices and required menus; ordinary shops and navigation retain their controls.
- [Evolution result handling](evolution_result_patches.py) jumps to the evolved reveal, completes camera and effect cleanup, and shows the evolved Pokémon and congratulations message until a fresh A press. Holding A through the skip cannot dismiss it. Repeated skips cannot rewind or bypass the result. Only the native evolution task uses this partial skip.
- [Credits handling](credits_patches.py) lets a held Plus (the same prompt, one second) start the stock credits close animation and task completion, including bypassing the separate final-image timeout through its normal fade.
- [Favorite throw items](favorites_patches.py) restrict the field item selector to favorited, carried throwable items when any are available. With no eligible favorite it shows the full item list. Inventory contents, ordering, quantities and the Pokémon selector are unchanged.
- [Small QoL overlays](patch_definitive_scripts.py) cap each Bagin upgrade at 5,000 (earlier cheaper prices remain), remove only the other-game-save requirement from the postgame Shaymin/Darkrai requests, and add the Sea's Legend party/time/location clue to its English request text. The mythical requests still require postgame progression.

The stale “Wake up!” bug came from leaving the previous message open while the skip path suppressed later messages. Choice wrappers now finish closing that window, display the full current question, wait for a separate answer input, then clear it before resuming the skip. Native identity screens and notification cards similarly wait for message close completion before taking over the UI. Native busy guards prevent Plus from starting a scene skip while a choice or required menu is already open.

The final game bytes also passed an Android A-key hold through a Quilava skip: the input stayed down for 15 seconds, and the clean Hisuian Typhlosion model and congratulations remained visible both during the hold and two seconds after release. A fresh A advanced to the stock new-move card; the next A returned to the satchel. This test uses Android keycode 96, not the ambiguous raw-controller injection from earlier diagnostics. Independent save comparison confirms valid Hisuian Typhlosion (species 157, form 1, level 36), all other party records and all pastures unchanged, and unchanged inventory and money. The expected Quilava evolution and Typhlosion Pokédex entries advanced. Evidence is `evolution-research-v12-runtime.json` and `evolution-key96-v12-save-verification.json` in the session QA output.

Evolution cannot use the ordinary full-movie skip: that path completes the task before its result can remain visible. The evolution-specific path preserves visibility changes, ends already-active expired particle lifetimes, and resumes the stock final camera/material/result commands. Replaying expired transform commands was unsafe because their objects had already been released; those commands remain skipped.

Build from an unmodified extracted update with merged RomFS, using the existing rewriter Python environment:

```sh
python3 nxnative/scripts/build_arceus_definitive.py --extract /path/to/extract/v262144 \
  --output dist/arceus-definitive-bundle --python /path/to/rewriter-venv/bin/python3
```

Run with `--check` first to validate inputs without writing output. The builder checks the supported build ID, exact resource hashes and patched-function signatures; it rejects occupied or symlink output directories, conflicting overlays and low disk space. Unchanged script bodies are preserved and included in the input manifest, rather than claimed to have a separate baseline hash guard. The bundle contains native `main`, merged RomFS overlays and source/input/output hashes. Native main is always rewritten; imported game helpers are included in its dependency stamp. No game binaries or saves belong in git.

Native behavioral checks live in `dm/tools/tests/test_pla_cutscenes.py` and `dm/tools/tests/test_pla_favorites.py` (Unicorn; cutscenes additionally need `PLA_TEST_MAIN_IMAGE`). Event and QoL checks execute generated Lua 5.3 bytecode against instrumented game interfaces; see [event tests](test_event_skip.py) and [QoL tests](test_definitive_scripts.py) for asset/runtime arguments. They cover nondefault/repeated choices, paginated questions, missing helpers, wisp/retry/puzzle outcomes, all Bagin upgrade prices and the exact per-phase mythical request conditions. [Builder tests](../../tools/tests/test_arceus_definitive_build.py) cover dependency tracking, preflight, output protection and failed-build cleanup.

Live checks use separate `DM_SAVE` directories. The maintained [PKHeX fixture tool](../../../scripts/arceus_fixtures/README.md) derives disposable fixtures from copied saves and records hashes and modified blocks. It checks that its input remains unchanged. Representative device checks are required in addition to bytecode/native tests: instruction execution alone cannot establish correct camera, effects, UI text or quest transitions.

Device validation: the opening sequence reaches free movement with correct identity titles, readable questions and nondefault answers; early Buizel and late Luxio skips show clean Floatzel/Luxray results; repeated skip and held-A tests preserve the result until a fresh A. Normal Quilava evolution after canceling the skip prompt also passes, including Hisuian Typhlosion form 1 in the saved party. All inspected party checksums are valid. Favorite-only selection and clearing the last marked favorite also passed. Survey/Pokédex reports remain visible when Plus is pressed, and skipping into the report opens a clean usable menu; the following Volo scene skips back to normal village control. A Bagin purchase changed 11,966 money/30 upgrades to 6,966/31 in the saved fixture. Both Sea's Legend journal fields fit and show the party/time/location clue correctly. Ceci's stock credits replay also passes using an isolated PKHeX fixture: Plus closes the scrolling staff roll; a fresh Plus after the final image opens closes that image early through the normal fade and returns to Ceci. Recorded image visibility was about 1.5 seconds versus the stock 300-update (~5 second at 60 Hz) wait. Dialogue finishes and the field menu opens normally afterward. The temporary replay-trigger override was removed before these checks. A separate downloaded completed-story save, edited with PKHeX to clear both linked-save flags and reset only the two request phases, verified Shaymin/Darkrai availability and acceptance: both phases advanced 0→1, appeared on the board after reloading, and reached 10 when accepted. Both linked-save flags remained false in the saved result. Darkrai's introductory dialogue also skipped back to normal field control.

Coverage limits: these are representative device tests, not a playthrough of all 799 enabled entries. The full v9 candidate also passed a normal Shaymin capture and saved Request 92 completion (phase 255), with the linked-save flags still false. Exactly one new valid Shaymin record was added and all 321 pre-existing stored records remained byte exact; party identities and slots were preserved through the legitimate catch experience update. Darkrai completion was tested through a temporary NPC replay of the unchanged completion scene and exact stock action list, with the genuine phase-20 checkpoint. Plus at Cael’s first line reached Request 93 Complete and Exp. Candy XL ×1; dismissing that card passed through the authored outgoing fade and restored visible field control. The saved phase advanced 20→255, the clothing flag enabled, the spawn flag cleared, and exactly one Exp. Candy XL was added. All 328 Pokémon, Pokédex, capture-report records and money were preserved. The temporary trigger was removed and the exact 847 shipping overlay paths and hashes restored. That replay validated completion and fade recovery. Supplemental testing on the unchanged v12 package also completed a natural level-70 Darkrai battle and capture from an isolated pre-intro fixture. Plus at Cael’s untouched first line reached Request 93 Complete and Exp. Candy XL ×1; fresh A returned to visible field control. The manual save contains exactly one new valid Darkrai, phase 93 at 255, the clothing reward enabled, spawn disabled, and both linked-save flags still false. All 328 existing Pokémon identities remain; all existing pasture records are byte exact, and party changes are limited to individually audited battle fields. Two Ultra Balls and one Stealth Spray were consumed, the two setup favorites are recorded, and Candy XL total increased 9→10. The main and transactional saves match. Evidence: `darkrai-natural-save-verification.json`, `darkrai-natural-completion-audit.json`, and `darkrai-natural-coverage-proof.json` in the supplemental QA output. The earlier replay evidence remains `darkrai-replay-v12-plus-save-verification.json`, `darkrai-completion-replay-v12-provenance.json`, and `research-v12-final-device-handoff.json`. Earlier synthetic fixtures checked only the unlock predicate; the later completed-story fixture establishes the availability/acceptance results above. Seventeen metadata IDs lacking script resources or a discovered dispatch reference and three registry-only sidequest helpers without any discovered dispatch reference remain excluded. The added research, pasture and travel paths have separate validation requirements below. Medi's first dialogue exposed two separate skip defects. Bypassing message-resource readiness could unload a pending resource; preserving that wait in 121 scripts prevents that sequence. The v7 follow-up completed the entire coroutine but stayed black: a diagnostic confirmed Finalize and RecoverFade returned with both fade-intent flags false. The source fix also records authored FadeIn/FadeOut before Plus, so recovery retains the last intended visible/black state. Both helpers are guarded in all 799 selected scripts. With the v7 native bundle plus the two-helper Medi fade fix (script SHA-256 `c9dac22adbb53b21278356f633ac2c3ed2db1dc692999b58759fc91ff661eadb`), both fresh-reward and duplicate-Gracidea Plus tests returned to visible gameplay without a crash or hang. Saved inspections confirmed Request 92 phase 20 and exactly one Gracidea in both cases, with both external-save flags false and all party checksums valid. Evidence: `medi-fade-fix-v7-current.png`, `medi-fade-duplicate-v7-current.png` and the corresponding saved fixture inspections under the session output. The full v9 composition repeated the fresh Medi skip successfully: one Plus returned to visible control, Request 92 advanced 10→20, Gracidea advanced 0→1, and party/pasture records remained byte exact. The saved main and transactional main matched. The final-byte Darkrai completion replay above covers the authored outgoing-fade handoff.

### Sprint, mount selection, and pickup priority

The Android pause menu's **Sprint** row offers **Original**, **Hold stick**,
**Toggle stick**, **Hold B**, and **Toggle B**. The profile defaults to Hold stick.
The selected binding applies on foot, Wyrdeer, Basculegion, and Braviary; Sneasler
and Ursaluna retain their specialized controls. A toggle stops when ground
movement stops and resets across mount or mode changes. After a transition,
toggle mode requires releasing the chosen button and pressing it again. Hold
mode continues to follow the held button. Braviary can keep its
toggle while the stick is neutral. With a B binding, moving B sprints and a
stationary B press crouches on foot. The on-foot and mounted Dash glyphs follow
the selected binding; mounted glyphs refresh after a setting change without
remounting. Jump, Dive, and Sneasler Let Go keep their original prompts.

The setting is saved per app. The profile opts into the generic
[Android sprint preference bridge](../../../docs/reference/services.md#opt-in-sprint-preference-in-the-android-pause-menu)
with `DM_SPRINT_MODE=hold` and `DM_SPRINT_BUTTON=stick` in
[`android.tsv`](android.tsv). Original restores the game's sprint controls.
For a direct-rewriter investigation build, `DM_PLA_CONTROLS=0` omits both
native controls features; malformed values fail the build. The Definitive Edition
builder explicitly enables them and does not inherit this environment override.
A controls-free build also needs the player overlay from before the sprint transform.

After a successful Sneasler or Braviary dismount, the ride selector returns to
the last successfully ridden Wyrdeer or Ursaluna in the session, provided that
ride is still unlocked. This updates the next ground-mount choice without
mounting automatically. Basculegion's water selection is separate.

Item pickup retains the stock arbitration. On foot and while moving on Wyrdeer,
a live Iron Chunk beside a climbable surface was collected without an unwanted
Sneasler transition; a later intentional A press climbed normally. Passive
instrumentation showed the proposed deferred-request guard never ran during the
valid moving pickup. That unproven mutation was removed instead of shipping it
as an improvement. These tests cover the exercised overlap, not every terrain
layout. Sneasler retains its basket restriction on throwing.

Implementation: [native sprint/config hooks](controls_patches.py),
[mount hooks](mount_qol_patches.py), and
[the two on-foot Lua sprint blocks](patch_controls_script.py). State words
`+0x250/+0x254` come from the host; `+0x258..+0x264` hold sprint state;
`+0x26c/+0x270` hold the ground preference and pending restore. Every native
site and both Lua instruction streams have source guards. The Lua patch runs
after the confirmed Wyrdeer throw patch and changes only prototypes 515 and 561;
restoring those two prototypes reproduces the prior overlay byte for byte,
including the intentional 90-update keep-feeding window.

Validation on Arch: 28 tests execute the emitted AArch64 hooks in Unicorn and
both sprint blocks in Lua 5.3. They cover bindings, hold/toggle edges, Original,
held context/mode/binding changes, B crouching, locked/unset mount choices, stock pickup observer preservation,
water handling, register preservation, the original native ride-ID dispatch,
Dash glyph changes/refresh and unrelated prompt preservation, and all source guards. The assembly is
rebuilt and compared against the checked-in words. Combined Odin gameplay
validation remains a separate release check.


### Research, pastures, and travel

- **View research:** select a party Pokémon in the satchel, or a Pokémon in a pasture, then choose View research. It opens that species in the Pokédex through the stock child-app lifecycle. The redundant Cancel row supplies the slot; **B** still backs out, and all gameplay actions, including Evolve, remain. Closing research is intended to restore the same selection. The [native shortcut](research_shortcut_patches.py) loads the shared Pokédex archive before creating the child controller; omitting that prerequisite caused the first device crash. The v5 attempt then exposed a separate child-activation flag mismatch that bypassed the Pokédex OnOpen callback. The source fix supplies the child activation flag and reproduces the old crash in a native regression. On the Odin with v6, View research opened Typhlosion's tasks from the party menu; B returned to the same selection. Reopening on Staraptor showed Staraptor's tasks, and B followed by Check summary displayed the normal Staraptor model and stats. Evidence: task scratch screenshots research-v6-open.png, research-v6-return.png, research-v6-staraptor.png and research-v6-summary.png. On v7, Landorus research opened from QA Pasture and B returned to the selected Pokémon; quitting and saving preserved its complete record. On v8 with a Spanish save, Name sort selected Arceus; View research opened its Spanish tasks and B returned to the same complete Pokémon record. On the final game bytes (v11/v12), evolve-eligible Quilava retained both Evolve and View research; its correct task page opened twice, B restored the same selection, and Evolve still worked.
- **Pasture tools:** in **All Pastures**, select a pasture and press **A**. The menu offers Open pasture, Sort this pasture: Pokédex, Sort this pasture: Name, Compact this pasture, and Next search match. Sorting affects only that pasture, orders by Hisui Pokédex or localized species-name order, and retains the order of ties. Compact preserves occupied Pokémon order. Next search match uses the active stock search across unlocked pastures. [Native operations](pasture_patches.py) move complete records through the game's swap routine; they do not reconstruct Pokémon. The selected-Pokémon menu remains available as before.
- **Travel to another area:** after reporting, choose the added follow-up option to open the stock departure map; Laventon also offers it when there is nothing to report. The [travel overlay](patch_direct_travel.py) retains unlocked-destination rules and all original report choices. It appears from story value 14000, except the special 26200 return-to-village sequence. Opening or cancelling the map performs no expedition clear or field snapshot. Only the added option carries a private marker through its native MapAction into one map model. For that model, the [native travel hooks](direct_travel_patches.py) permit field-to-field camp selection while retaining the original region and individual camp unlock checks. The source region is captured when the map opens; the model field later becomes the cursor-selected region and is not treated as persistent source provenance. Confirmed private departures select copies of the stock destination routes that snapshot the current field before the usual destination reset and warp. Cancel, close, reinitialization and failed creation clear the transient marker. Village, retreat, unknown contexts, unrelated scripted maps and ordinary fast travel retain their original routes. This is field persistence, not a forced disk save; autosave preferences are unchanged. The composed script still suspends scene skipping while the choice is open.

All ten inventory and report-message language banks receive readable **English
fallback labels for the new actions**. Existing localized text stays unchanged;
this is not a translation of the new features. English battle control help and
the Sea's Legend clue remain English-only. On v9, the Battle controls
page and the full Targets and Action Order survey tip were checked on the Odin:
the ZL/Y labels and L/R style guidance fit without clipping. This changes help
text only; combat behavior is unchanged.

### Release checks and current limits

The current v12 candidate has 847 RomFS overlays and native SHA-256
`3b2a30ff216e7b151ee9a5d1475abd95d03139bd112c4f9a924dce357e7b8a26`.
Its manifest SHA-256 is `7afcca3bfc3bf4a36774e6984db7a7da376b8e2b6ba998a664a2194d85d9d0a8`.
It was built from committed source `595491e58edc472c9823ce665033fddec7496f05`.
All 848 game files (native plus overlays) are byte-identical to v11; v12 only
cleans source whitespace and validation documentation. The unproven pickup
guard is absent. The complete forward package now passes all 19,122 installed-file hashes and runs with merged RomFS, without `DM_ROMFS_OVERLAY`. The physical package passed favorites/filter fallback, a moving Wyrdeer held-ball throw, evolve-eligible party research and return, and the held-A evolution-result test. Paired rollback passed all 19,122 installed-file hashes and loaded the evolved fixture in Jubilife. Final reinstallation also passed, including fresh Typhlosion research opening/return. The original normal save and exact settings were restored afterward; all six original save files still match their baseline hashes.
The v8 candidate was rejected after live testing found that moving B could
still crouch: its hook cleared the buddy-action byte at input offset `0x1c`,
while the game registers `crouchButtonTrigger` at offset `0x01`. v9 corrects
that offset; the added native regression executes the original registration
code and checks preservation of all unrelated input bytes. Live v9 checks confirm that B while moving no longer crouches. Stationary B
still crouches; holding B while moving from that stance runs, then releasing B
returns to the previous crouched stance. Live v9 checks also passed Hold stick on foot, Wyrdeer and Basculegion; Toggle B; held-stick reset across foot-to-Wyrdeer transition; Toggle stick during Braviary flight; and restoring either Wyrdeer or Ursaluna after Sneasler and Braviary dismounts. Original restored the stock Wyrdeer B Dash prompt. All five settings were selected in v7, and Hold B/Hold stick persisted across later restarts. Those v9 checks were representative; the later [supplemental sprint checks](#supplemental-sprint-checks) cover the remaining supported mode/context cells.
An independent check matched all 861 manifest output hashes and all 85 recorded
build-source hashes. All 855 installed native/overlay files match v11; the temporary
pickup diagnostic and resident archive have been restored to shipping/original bytes;
both original save files still match their preserved hashes. These checks establish bundle integrity, not gameplay
correctness. The native state reservations are separate: scene UI `+0x248`,
sprint/mount `+0x250..+0x270`, and pasture return state `+0x380..+0x38f`.
Research uses the controller's parameters; private travel uses transient words at `+0x440..+0x45f` for its pending request, action/model identity and captured source region. These are not save data.

| Check | Source or automated evidence | Odin evidence and remaining check |
|---|---|---|
| Research shortcut | [13 native/message tests](../../tools/tests/test_pla_research_shortcut.py): action preservation, lifecycle calls, archive-load order, child activation, all language banks | v6 party checks passed: Typhlosion and Staraptor tasks, B returning to the same selection, repeated open/close, then normal Staraptor summary. v7 pasture Landorus open/return passed. v8 Spanish pasture research and B-return passed on Arceus. Final-byte Quilava checks also passed with Evolve available: correct research, same selection on return, repeated opening, and successful evolution afterward. |
| Pasture sort/compact/search | [14 native/message tests](../../tools/tests/test_pla_pastures.py), including the stock full-record swap, cursor restoration and no-match overview close | v7 Pokédex sort passed: stable Hisui order, only the selected pasture changed, all full-record multisets preserved, other pastures and party byte exact, all checksums valid. v8 Name sort passed in Spanish: stable species-name order, selected pasture only, complete-record multisets preserved, other pastures/party byte exact and valid checksums. v9 Compact passed in Spanish: QA-01 through QA-13 packed into slots 0–12 in original order, remaining slots empty, with only the selected pasture changed and all full records/checksums preserved. After saving and restarting, Compact and the untouched Keep Order pasture persisted. Dialga search advanced across two pastures and wrapped; repeated Bidoof no-match retained the cursor. Search → X → B cleared the query and removed Next search match, with no stale selection on reopening. Search changed no Pokémon records; both saved copies matched. |
| Direct travel | [5 Lua/data tests](../../tools/tests/test_pla_direct_travel.py): original branches and 159 trigger records preserved, 18 scoped destination copies, story gating, ten label banks; [12 native tests](../../tools/tests/test_pla_direct_travel_native.py): private request/action/model identity, original region/camp unlock gates, map lifecycle and confirmed dispatch, all modes and field/Village/special regions. Builder Lua test waits for the travel choice with scene skip active/inactive. | Final game bytes passed visible map opening/cancellation both normally and with Plus, followed by actual Fieldlands→Coronet Mountain Camp travel. The normal Village→Mountain Camp route and Front Gate fast travel also passed. Saved comparisons preserve money, full Pokémon records, Pokédex, capture-report list, quest phases and the disabled autosave setting. The Shaymin respawn flag resets equally on both routes. Empty/default outbreak blocks are preserved. Supplemental active MO/MMO cancellation, spawning and departure checks also pass within the [scope below](#supplemental-active-outbreak-checks). Direct travel retains bandit assignments that the Village visit rerolls. A genuine saved Shaymin catch also passed report → direct Coronet travel → report again: money 545,100→545,700→545,700, one pending capture→zero→zero, and the second interaction says there is nothing to report. Party, pastures, inventory, Pokédex and quest phases are byte exact through both transitions; the saved main and transactional copies match. Evidence: `shaymin-report-final-v12-save-comparison.json`. A separate autosave-enabled map cancellation preserves money, Pokémon, items, Pokédex, coordinates, quest phases and flags in the manual post-cancel save (`travel-v12-autosave-cancel-save-comparison.json`); that manual test did not establish automatic-save timing. Later paired enabled/disabled travel tests establish the [automatic main-save behavior below](#supplemental-automatic-save-checks). The complete-package smoke passed its available report route; story phase 27020 forces the stock Village return before free travel, as documented below. |
| Sprint/mount/pickup | 28 native/Lua tests described above | v9 sprint bindings, hold/toggle transitions, persistence, Original prompt and both preferred ground mounts after Sneasler/Braviary passed as described above. v8 moving Wyrdeer hold/release passed, with the identical player overlay in v9. The stationary on-foot pickup overlap passed in both v9 and the stock-pickup control; it is a no-regression check, not proof of changed priority. A proper Android A key event during moving Wyrdeer pickup collected the item and stayed mounted; passive counters showed the proposed deferred guard was never entered. The unproven guard was retired, and an intentional A climb remains covered. Later functional tests complete the [supported sprint matrix and additional edges below](#supplemental-sprint-checks). |
| Scene resource/fade recovery | [2 resource-lifetime tests](../../tools/tests/test_pla_message_loading.py) and [3 fade tests](../../tools/tests/test_pla_skip_fade.py): 121 waits, 1,598 guarded fade helpers, real Lua late-skip regression and outgoing-black preservation | v7 plus the Medi fade fix passed both reward branches, saved phase 20 and one Gracidea. The v8 garden scene also skipped to visible play, changed the flowers and saved Request 92 phase 30 with its spawn flag true. Full v9 Medi skip passed with visible control, saved phase 20 and exactly one Gracidea. Final-byte Darkrai completion replay also passed: the reward card closes, an actual outgoing fade occurs, and normal field camera, HUD and movement return. Quest phase and reward side effects were saved correctly; the diagnostic trigger was restored afterward. Supplemental natural capture → first-line Plus → reward → visible field also passed on unchanged shipping bytes, with the new Darkrai and completed request independently verified in the save. |
| Full composition | [12 builder tests](../../tools/tests/test_arceus_definitive_build.py): source/helper guards, ordered player transforms, shared labels/report overlay, output protection | Combined build with the matching host; clean evolution result, scene choices, reports, favorites, satchel recovery and battle help. The fixed Medi skip passed on full v9. |

#### Supplemental active-outbreak checks

The unchanged v12 package passed additional Odin checks on 2026-11-17 using a
community save with genuine outbreaks. The Village fixture changed language
only. Separate coordinate-only copies enabled actor inspection; those copies
do not establish a traversed approach route.

Opening the added travel map and canceling preserved the complete Toxicroak MO
block, seeds and spawner block. All 12 Coronet MMO groups also retained their
species, positions, counts, tables, seeds and unrevealed state. That MMO block
changed only one counter, consistent with elapsed time; its units are not
claimed. Discovery messages and visible Toxicroak/Yanma actors were observed,
and the saved records show four spawned in each inspected group. No capture
or bonus-wave completion is claimed.

Direct departure cleared Toxicroak; returning did not restore its marker or
saved encounter. Leaving Coronet cleared its MMO and placement flags. A stock
Village-return route from the same active-MO checkpoint also cleared Toxicroak.
The routes generated different new outbreaks: direct arrival produced a valid
Coronet MMO, while the Village visit generated a Coastlands MMO that cleared
when leaving for Coronet. These checks establish the observed encounter
lifecycle, not identical random generation across routes. Pokémon records,
items, money, Pokédex, capture reports, quest phases, story and autosave remained
unchanged through the route comparisons; main and transactional saves match.
Evidence is `outbreak-supplement.md` and the linked comparison reports in the
supplemental QA output. One earlier MMO attempt expired before opening the map
and is excluded from active cancellation coverage.

A later full-wave attempt remains incomplete. The disposable fixture spawned
the intended actors, but the test did not progress past a satchel input check
to a battle: no defeats or catches occurred. Fresh host logs confirm that the
guest resumed and rendered; the failed Back-button check does not establish
a travel or shipping-code regression. Actual clearing of the eight base and
six bonus actors, the final completion message and saved-state verification
remain open. Evidence is `mmo-runtime-attempt-summary.json` and
`mmo-input-diagnosis.json` in the edge-case QA output.

#### Supplemental sprint checks

The five sprint modes across foot, Wyrdeer, Basculegion and Braviary now have
functional runtime coverage: 16 cells were observed freshly on unchanged v12.
Four retain prior v9 results with unchanged controls source: Hold stick on
foot/Wyrdeer/Basculegion and Hold B on foot. This is binding, hold, release,
toggle and reset validation, not a quantitative speed benchmark or a claim
that all 20 cells were rerun on v12.

Timed physical inputs, recordings and read-only state samples confirm both
ground toggle bindings stop and require a fresh press after movement resumes.
Both flight toggles retain sprint through neutral stick input and clear on the
second press. Hold stick and Hold B follow the held button across mounting;
Toggle B clears its latch across mounting and needs release plus a fresh press.
The new Toggle B crouch check also preserves the stationary crouch action.
Held preference changes remain covered by native tests; opening the host menu
clears raw controller state, so menu changes cannot establish that held edge.

All three eligible mounts show the new Dash glyph immediately after a binding
change without remounting; Jump and Dive keep their original prompts. Original
and Toggle B also passed fresh process persistence checks. The subsequent
fresh MMO boot confirmed Toggle stick as well, completing persistence evidence
for all five settings together with the earlier Hold stick and Hold B checks.

Recordings obscured by the Odin pixel-refresh screen, interrupted by wild
Pokémon or using the wrong mount context are excluded from the relevant claims.
A focused Basculegion rearm check completes the sequence whose earlier ending
reached shore. A disposable noon fixture changed only its clock; an independent
comparison verified every other decoded save block unchanged. Sneasler and
Ursaluna keep their specialized controls. Evidence is `sprint-matrix-results.json`,
`sprint-runtime-results.txt` and the independent clip review in the edge-case
QA output.

#### Supplemental automatic-save checks

On unchanged v12, paired disposable saves differed only in the stock autosave
setting. The game Settings screen confirmed value 0 as Enabled and value 1 as
Disabled. Neither route used the Trainer card or a manual save.

With autosave enabled, opening the added travel map and canceling left both
main copies byte exact and produced no commit in the observed cancellation
window. Confirmed Mirelands-to-Coronet
Mountain Camp travel produced one successful atomic commit and matching new
main copies. The saved destination is Coronet; a fresh boot from those exact
bytes returned to Mountain Camp. Party, pastures, items, money, Pokédex,
capture reports and quest phases were preserved. The source Toxicroak outbreak
cleared as expected on departure.

With autosave disabled, the same departure reached Mountain Camp but left
both main copies byte exact, including after ten additional seconds at camp.
The game still committed a valid Coronet `backup` and an eight-byte `main2`;
disabled therefore means that the normal main save did not advance in this
test, not that no files were written. The backup's core progress invariants
also passed. The original save-dispatch instructions and preference accessor
are unchanged in v12; eight original-instruction dispatch tests and two accessor
tests, with file I/O and readiness mocked, confirm the stock conditional main
write and independent backup scheduling. The disabled three-file directory
was not reloaded through Continue. The meaning of `main2` and recovery-menu
loading were not tested. The backup's
newly generated MMO differs from the enabled main snapshot;
these observations do not establish identical generation or save timing for
all travel routes. Evidence is the `autosave-on-arrival-comparison.json`,
`autosave-off-arrival-comparison.json`, `autosave-off-backup-comparison.json`,
`stock-autosave-dispatch-proof.json`, and guarded input/commit observations in
the edge-case QA output.

- [x] Preserve the confirmed timing/Wyrdeer baseline, then verify the composed player script.
- [x] Compose shared inventory labels and the report script explicitly; reject unexpected overlay collisions.
- [x] Record supported version, inputs, helper sources, build environment, tool versions and outputs in the bundle manifest.
- [x] Complete the bounded device checks above and record the exact tested native/host/overlay hashes and coverage limits.
- [x] Stage the signed APK and complete matching data pack plus paired rollback through the existing porter data-pack builder.
- [x] Verify the complete-package update, rollback and final update on Odin with an isolated save; restore the original normal session and settings.

The v9 candidate is not release-qualified: after a real Shaymin report paid 600 once, choosing Travel to another area from the Plus-active follow-up left the screen black; B did not restore it. A composed AdvResult diagnostic now fixes the skip visibility failure: early Plus and Plus at the open choice both lead to a visible map, and B returns to visible camp. Its SHA-256 is `f8ad18bfb02acff2ea73ae3ef5c7a901a1a649d08908273929275b97704939a8`. The wrapper preserves authored fade intent around its own temporary fades; after successfully showing a required choice, it supplies visible continuation only when the event authored neither direction. Existing and later authored fades remain authoritative. The actual generated helpers, choice wrapper and AdvResult finalizer pass 23 combined Lua scenarios. The separate v9 availability failure is also resolved: v11/v12 exposes Go Here and the unlocked Coronet camp list, then reaches Mountain Camp with normal control. The replacement preserves authored fade intent and positively scopes the native travel route. Final-byte Darkrai completion/fade replay and genuine Shaymin report → direct travel → no duplicate payment checks now pass. The final complete-package smoke now passes research/evolution, favorites, moving Wyrdeer throwing, the available early-story report route and Volo Plus skipping. Update, rollback and final update each verify all 19,122 installed payload files and a fresh isolated-save boot. These representative checks do not constitute a complete story playthrough.

### Map travel dialog layout

The [map picker patch](map_picker_patches.py) moves the native camp question
and its choices into the open space left of Missions & Requests. At 1920x1080,
the question spans X=140..1160, Y=736..935, and the choices share its center
at X=650. Both move 310 units left and 64 units up from the previous centered
layout, preserving their gap and leaving about 47 pixels above the map's inner
bottom edge. Native size, row spacing, cursor, camp choices and travel rules
remain unchanged. The patch covers Village departure and direct field travel.

The exact map show call resolves the visible question actor's unanimated all
parent and saves its original X/Y. Restore hooks use the live MessageView on
completion, generic message setup, actor release and view destruction; saved
pointers serve only as identity checks. Ordinary NPC and inventory dialogs
retain their native positions. A one-shot context mark scopes the choices'
first sizing pass, including the verified asynchronous MessageView opening path.
The native position setter and cached choice anchor update together using the
measured window width and authored 45-unit corner offset.

The v15 build cleared the mission panel but kept the question on the map's
bottom border. The v16 build was tested on the Odin on 2026-11-17 using isolated
saves. Matching screenshots confirm both question and choices move up exactly
64 pixels while retaining their 30-pixel edge gap. The complete question
outline and shadow clear the map frame, leaving roughly 40–47 visible pixels
beneath them, and the full mission panel remains readable.

Village departure and direct field travel were checked with three/four-option
menus. Quit, cancel/reopen, ordinary NPC dialogue before/after cancel,
inventory placement and Mountain Camp selection followed by camp arrival pass.
Reopening does not accumulate either offset. All 51 focused map/travel/builder
tests pass without skips; scoped Ruff and Pyright checks pass. Other languages
and a two-option live menu have not been visually checked.

All 847 overlays, feature metadata, the builder and signed APK are unchanged
from v15. The existing pipeline staged the complete v16 package and a pinned
exact-v15 reverse delta. The device used a controlled native-only update;
all 19,122 installed payload files were verified afterward. This does not
claim a new full-installer update/rollback qualification; the staged legacy
rollback remains the v3 pair. The six original save files, environment and
settings were restored and hash-verified, and the normal session was handed
back paused.

### Options, packaging, and rollback

The supported bundle options are `--keep-all-throw-items`,
`--keep-mythical-save-gates`, `--no-sea-clue`, and `--bag-price-cap N`.
They require a fresh output directory and rebuild; they are recorded in the
manifest. The builder clears inherited `DM_*`, `RT_*` and `PYTHON*` variables,
so setting a native feature flag in the launch environment does not disable an
already patched feature. Direct-rewriter diagnostic flags such as
`DM_PLA_RESEARCH_SHORTCUT=0`, `DM_PLA_PASTURES=0`, `DM_PLA_CONTROLS=0` and
`DM_PLA_DIRECT_TRAVEL=0` and `DM_PLA_MAP_PICKER_LAYOUT=0`
apply only when generating native code. Rebuild the corresponding overlays as
a coherent set. **Sprint → Original** is the available runtime sprint opt-out.

The builder produces native code and overlays, not an installable APK. Package
them with the matching Android host and profile using the existing
[porter pipeline](../../../../porter/pipeline.py) and
[installer](../../../../porter/install.py); the host supplies the sprint setting
and shared-state bridge. A private final candidate should remain under
`dist/release/arceus-definitive-1.1.1-<candidate>/`, with the pipeline's APK and
`<Game>-data` pair, the bundle manifest, an outer checksum index covering the APK
and data pack, the signing-certificate identity, and a validation record naming
the tested fixture hashes. Keep the previous tested pair and its manifests as
the rollback target. The immutable source bundle can stay in its existing
`dist/arceus-definitive-bundle-<candidate>/` directory; avoid redundant copies of
the full RomFS. No candidate has been published. Earlier candidates are retained as QA
evidence and must not be substituted for the final qualified pair.

The private v12 package is staged at
`dist/release/arceus-definitive-1.1.1-v12/`: `forward/` holds the new signed
host plus the complete v12 data pack; `rollback/` holds the previous signed
host plus the complete v3 data pack. Both APKs have the same verified signer.
Each pack has 19,122 files and retains the installed 60 fps shader/SDK/Turnip
inputs. Game payloads are hardlinked from hash-verified sources; overlays
replace links without writing through the original files. The outer checksum
index covers 38,256 files, including the staging script and all manifests.

The complete-package fixture starts at story phase 27020. Its eight pending captures require the authored return to Jubilife and Volo encounter, so this cycle does not exercise the free-travel choice. That early-story route remains intact; later-story tests on the byte-identical final game files cover map entry/cancel, actual cross-region travel and reporting a genuine catch exactly once. The package smoke separately verifies the merged research/evolution/player assets, favorites, and the normal report path.

The first full-device hash pass caught six same-size pre-existing differences in stock Tips and localized message assets that the normal installer had skipped. Their origin is unproven. The six prior files were saved in a protected backup, then replaced from the exact immutable complete package. The guarded retry passed all 19,122 payload hashes. Neither the release package nor its test harness was changed to accept the mismatch.

The installer's RomFS shortcut can miss changed files of the same size.
Enforce each pair's `must-replace-and-verify.json` after normal complete-pack
installation: replace and SHA-256-check all 860 listed files, with
`nx2a-data.json` written and verified last. A bulk hash check also covers every
remaining payload file, establishing all 19,122 installed file hashes per phase.
The list includes the union of
848 current/prior overlay paths, so removed changes return to stock bytes;
this includes `English/common/btl_app.dat`. The packs use merged RomFS and
omit `DM_ROMFS_OVERLAY`, `DM_SAVE` and `DM_KBD`. Packaging/source hashes are
verified. The complete forward → rollback → forward-final cycle passed on Odin, with all 19,122 installed files verified in each phase and the saved evolved fixture loading correctly throughout.

Final runtime evidence is recorded in `package-v12-gameplay.json` and `package-v12-research-travel-runtime.json`. Independent save comparisons pass 14 evolution/throw preservation checks and 12 report-preservation checks. The report paid ₽1,966 for eight existing captures, preserved all items and pastures, and made only the expected party HP/PP heals. The early-story route advanced 27020→27200 and Volo Plus returned to visible field control.

The normal user session was restored without importing a save: original `save/` and `save.work/` files and host settings remain byte exact, the packed environment has no test-save or loose-overlay override, and the original level-31 Quilava, 32 Poké Balls and ₽20,457 were visually confirmed. The Odin is paused with automation ownership released. The private permanent archive destination is `/home/james/Releases/arceus-definitive/1.1.1/`, containing the paired complete packages, checksum inventories and final QA evidence; game binaries and saves are not committed or publicly published. The repository has no Forgejo remote, so the unmerged `codex/arceus-definitive` branch and worktree are retained and no remote push is attempted.

A private delta capsule is a different artifact from a complete porter data
pack. Keep its folder named data-delta, include an explicit destination/hash
list and a reverse delta, and apply only those listed files through the
controlled test deployment. Do not pass that folder to porter.install:
the installer's complete-pack reconciliation removes absent files beneath
mods and RomFS. Record both the update pair and rollback pair, preserve saves
and settings, and verify all selected files before restarting the app.

Export the current save before changing the installed pair. A normal same-signer
update retains app saves and settings. Restore both the previous APK/host and its
native/overlay data for rollback, checking the old manifest; restoring only one
component can leave incompatible behavior. The installer writes the data manifest
last, but the device transfer is not an atomic rollback transaction. Signer
replacement uninstalls the app and deletes its internal saves, so it is not the
save-preserving update route. Keep production saves separate from the disposable
`DM_SAVE` fixtures used for testing. Game binaries and saves remain private and
outside source control.

## Definitive Edition options

`nxnative/scripts/build_arceus_definitive.py` builds the Definitive Edition: the native main and the RomFS files that go with it. Each of its opinionated changes is a
boolean in `definitive_options.tsv` beside this file (`name<TAB>1|0`; all on is the v17 build on the Odin, and the default build reproduces v17's outputs byte for byte).
`--option name=0|1` overrides one for a single build. An option turns its native hooks (the `DM_PLA_*` switches the rewriter reads) and its RomFS files on or off together:
`cutscene_skip`, `favorites`, `research_shortcut`, `pastures`, `direct_travel` (with its map dialog), `controls`, `bag_price_cap` (off: Bagin's prices as they are),
`mythical_requests`, `sea_clue`. The fixes are not options: 60 fps timing, the self-satchel, the moving Wyrdeer throw and the battle control help text are always built.

    .venv/bin/python3 nxnative/scripts/build_arceus_definitive.py --extract <1.1.1 extract with ExeFS/main and RomFS> --python .venv/bin/python3 --output dist/<new folder> [--option controls=0]

The porter does not build it: it ports only from NUP containers, and Arceus is at hand as an XCI/NSP and its extract.
