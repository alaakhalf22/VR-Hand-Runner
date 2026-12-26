# VR Runner: a hand-controlled endless runner with head-coupled perspective

Virtual Reality course project. An endless runner game, in the spirit of Subway Surfers, that you play **with your hands in front of the webcam**. The camera **follows your head**, so the screen behaves like a window into the 3D world.

No VR headset is needed: everything runs on a normal laptop with its webcam.

## Screenshots

**The game**: trains, barriers to jump over, red bars to slide under, and coins
![Game](images/game.png)

**Hand tracking**: the 21 hand landmarks found by MediaPipe (camera image hidden), and the head position that drives the camera (`Head: x, y, z`)
![Hand tracking](images/hand_tracking.png)

## VR techniques used

| Technique | How it works in the project |
|---|---|
| **Head-Coupled Perspective (Fish-Tank VR)** | The webcam tracks your face. When you move your head, the virtual camera moves too, and the view frustum is shifted off-axis, so the scene looks like real depth behind the screen. Press `H` to switch it on/off and compare. |
| **Natural interaction (hand gestures)** | MediaPipe tracks your hand. A quick swipe left/right changes lane, a swipe up jumps, and a swipe down slides. |
| **Spatial audio** | The train sound gets louder as a train comes closer and is panned left or right depending on its position. |
| **Immersion** | Continuous 3D world (tracks, trains, barriers, coins, buildings), fog for depth, increasing speed, score and sound effects. |

## How it works

```
 Webcam ──► hand_head_tracker.py ──UDP (127.0.0.1:5052)──► vr_runner_game.py
            (MediaPipe hands + face)    JSON: gesture + head x,y,z     (Ursina 3D game)
```

- **`hand_head_tracker.py`** reads the webcam with OpenCV, detects the hand (MediaPipe Hands) and the face (MediaPipe Face Detection), turns fast hand movements into gestures, and sends the gesture and the head position to the game over UDP.
- **`vr_runner_game.py`** is the 3D game built with **Ursina** (Panda3D). It receives the data, moves the player, and updates the camera from the head position.

## Controls

| Action | Hand gesture | Keyboard |
|---|---|---|
| Move left / right | swipe left / right | ← / → or A / D |
| Jump | swipe up | ↑, W or Space |
| Slide (or fall fast in the air) | swipe down | ↓ or S |
| Restart after game over | swipe up | R |
| Head-coupled perspective on/off | — | H |
| Practice mode (no game over) | — | P |
| Quit | — | Esc |

Avoid the obstacles: **blue trains** (change lane), **yellow barriers** (jump), and **red bars** (slide under). Collect the coins for extra points.

## How to run

Requires **Python 3.11** and a webcam.

```bash
py -3.11 -m pip install -r requirements.txt
```

Open two terminals in this folder:

```bash
# terminal 1: hand and head tracking (opens the webcam window)
py -3.11 hand_head_tracker.py

# terminal 2: the game
py -3.11 vr_runner_game.py
```

Sit in the middle of the camera view, keep your whole hand visible, and make quick, clear swipes.
The game also works with the keyboard alone if the tracker is not running.

## Files

| File | Description |
|---|---|
| `hand_head_tracker.py` | webcam tracking of the hand and the head, sends the data over UDP |
| `vr_runner_game.py` | the 3D game (Ursina) |
| `vr_coin.wav`, `vr_crash.wav`, `vr_hum.wav` | sound effects (the game creates them on the first run if they are missing) |
| `requirements.txt` | Python packages |

## Tools

Python · MediaPipe · OpenCV · Ursina (Panda3D) · UDP sockets
