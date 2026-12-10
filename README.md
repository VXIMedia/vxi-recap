# VXI Recap

Builds a game recap automatically from the program recording. The Producer
approves clips with a few clicks; nobody has to touch the replay system.

## What it does

1. Reads the game's play-by-play (every pitch and play, with times).
2. Scores each play: home runs, go-ahead hits, double plays, big strikeouts,
   reviews, walk-offs and so on. The big ones are suggested as **Keep**.
3. Cuts each clip from just before the pitch until just before the next pitch.
   The replays your operator rolled on air sit in that gap, so the clip has
   the live play **and** its replays.
4. The Producer screen lists the plays by inning. Click one to watch it,
   press **Keep** or **Drop**, nudge the start or end if needed.
5. **Build recap videos** makes, in the project's `output` folder:
   - `recap_full.mp4`: score card, then "1st Inning", its clips, "2nd Inning"...
   - `inning_01.mp4`, `inning_02.mp4`...: one package per inning.

It uses the NVIDIA graphics card for encoding when it can, and falls back to
the processor when it can't.

## Installing on the Windows PC

Download **VXI Recap.exe** (built automatically by GitHub every time the code
changes: repo > Actions > "Build Windows app" > latest run > VXI-Recap-Windows).
Put it anywhere, for example the Desktop, and double-click it. Python and
ffmpeg are already inside; there is nothing else to install. Windows may warn
the first time because the app isn't signed: click *More info* > *Run anyway*.

## Using it

1. Double-click **VXI Recap**. It opens in its own window.
2. **New game**: Browse to the recording, then pick the game from the
   schedule (date + level > Show games > click the game), or use a saved
   play-by-play file. Press **Start recap**.
3. If you didn't enter the recording start time, line the video up once:
   click any play, scrub to the moment of its pitch, press **Sync to this pitch**.
4. Keep or drop plays, nudge starts and ends, then **Build recap videos**.
5. **Open folder** shows the finished files. **Games** goes back to the start
   screen, where recent games can be reopened.

Games are saved in `Documents\VXI Recap\Games`.

Keyboard: ↑ ↓ pick a play · K keep · D drop · Space play the clip.

## Status

Stage 1 (working on a recorded game). Tested so far with a made-up game and a
test-pattern video; still needs a real recorded game.

Next: live mode (record off the SDI router during the game and build each
inning as it ends), replay-wipe detection to end clips exactly when the
replays finish, and crowd/commentary audio to help rank plays.

## Data rights

MLB Stats API data is for individual, non-commercial use. Using it on paid
productions needs written permission from MLBAM, or a licensed feed through
the team or league.

## For developers

    python -m recap                 # open the app window
    python -m recap new FOLDER --video program.mp4 --feed game.json [--recording-start 2026-07-04T02:04:00Z]
    python -m recap open FOLDER
    python -m recap export FOLDER
    python -m pytest tests
    python tests/make_fixture.py OUT --video   # fake game + test video
