"""
vr_runner_game.py
مشروع الحقائق الافتراضية - النسخة البديلة بـ Python (مكتبة Ursina)
لعبة Runner متل Subway Surfers، بتتحكمي فيها بإيدك، مع Head-Coupled Perspective

طريقة التشغيل (تيرمينالين):
  1) py -3.11 hand_head_tracker.py      <- تتبّع الإيد والراس (نفس السكربت القديم)
  2) py -3.11 vr_runner_game.py         <- اللعبة

التنصيب لأول مرة:
  py -3.11 -m pip install ursina

التحكم:
  حركات الإيد: يمين/يسار = تغيير المسار، فوق = قفز، تحت = انزلاق
  الكيبورد (للتجربة): الأسهم أو W A S D، Space = قفز
  H = تشغيل/إطفاء Head-Coupled Perspective
  R = إعادة اللعب بعد Game Over (أو حركة إيد لفوق)
  Esc = خروج

تقنيات الـ VR بالمشروع:
  1) Natural Interaction: التحكم بحركات الإيد عن طريق الكاميرا (MediaPipe)
  2) Head-Coupled Perspective (Fish-Tank VR): الشاشة بتصير "شباك" على عالم ثلاثي الأبعاد،
     والمشهد بيتغير حسب مكان راسك (Motion Parallax) مع Off-Axis Projection
  3) Spatial Audio: صوت القطار بيعلى كل ما قرّب، وبينسمع من جهته (يمين/يسار)
  4) Immersion: عالم بيتولّد لحاله بلا نهاية، ضباب للعمق، وسرعة بتزيد
"""

import json
import math
import os
import random
import socket
import struct
import threading
import time
import wave

from ursina import *

# ============================================================
# الإعدادات
# ============================================================
UDP_PORT = 5052            # نفس البورت اللي بيبعت عليه hand_head_tracker.py

LANE = 2.5                 # المسافة بين المسارات
SEG_LEN = 30.0             # طول قطعة السكة
SEGS_AHEAD = 4             # كم قطعة جاهزة قدام اللاعب
SAFE_SEGS = 2              # أول قطعتين بدون عوائق

START_SPEED = 7.0
MAX_SPEED = 18.0
ACCEL = 0.10               # زيادة السرعة بالثانية

JUMP_HEIGHT = 2.0
GRAVITY = -30.0
SLIDE_TIME = 0.8
FAST_FALL = -20.0

PLAYER_HALF_W = 0.4
PLAYER_H = 2.0

TRAIN_CHANCE = 0.45
COIN_CHANCE = 0.8

# الكاميرا
CAM_OFFSET = Vec3(0, 4.6, -7.5)
CAM_PITCH = 18
HEAD_MOVE_X = 2.0          # كم متر بتتحرك الكاميرا مع حركة الراس الكاملة
HEAD_MOVE_Y = 1.2
HEAD_MOVE_Z = 2.0
NEUTRAL_FACE = 0.22        # حجم الوجه بالقعدة العادية
FRUSTUM_SHIFT = 0.5        # قوة إزاحة هرم الرؤية (Off-Axis)

SKY = color.hex('#9ec7eb')

# إضاءة متقدمة (ظل وضو على الأشكال). إذا جهازك بيتحمّل، خليها True لشكل أحلى.
# إذا علقت اللعبة أو سكّرت لحالها، رجّعيها False.
NICE_LIGHTING = False

HERE = os.path.dirname(os.path.abspath(__file__))


# ============================================================
# 1) استقبال بيانات الإيد والراس من Python التاني (UDP)
# ============================================================
class Tracker:
    """بيسمع على UDP بـ Thread منفصل، وبيجمع الحركات الجديدة وموقع الراس."""

    def __init__(self, port=UDP_PORT):
        self.lock = threading.Lock()
        self.head = (0.0, 0.0, 0.0)
        self.hand = False
        self.face = False
        self.last_packet = 0.0
        self.last_gid = -1
        self.gestures = []
        self.ok = True
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.sock.bind(('127.0.0.1', port))
            self.sock.settimeout(0.5)
        except OSError as e:
            print('[Tracker] ما قدرت افتح البورت', port, ':', e)
            self.ok = False
            return
        threading.Thread(target=self._loop, daemon=True).start()
        print(f'[Tracker] عم استنى بيانات على البورت {port}')

    def _loop(self):
        while True:
            try:
                data, _ = self.sock.recvfrom(4096)
                msg = json.loads(data.decode('utf-8'))
            except socket.timeout:
                continue
            except Exception:
                continue
            with self.lock:
                self.last_packet = time.time()
                self.hand = bool(msg.get('hand'))
                self.face = bool(msg.get('face'))
                h = msg.get('head') or [0, 0, 0]
                if len(h) >= 3:
                    self.head = (float(h[0]), float(h[1]), float(h[2]))
                gid = int(msg.get('gid', 0))
                # أول رسالة، أو Python انعاد تشغيله: ما منطلق حركة قديمة
                if self.last_gid < 0 or gid < self.last_gid:
                    self.last_gid = gid
                elif gid != self.last_gid:
                    self.last_gid = gid
                    g = msg.get('gesture')
                    if g:
                        self.gestures.append(g)

    @property
    def connected(self):
        return time.time() - self.last_packet < 1.0

    def pop_gestures(self):
        with self.lock:
            g, self.gestures = self.gestures, []
        return g


# ============================================================
# 2) أصوات مولّدة بالكود (ما في داعي لملفات صوت)
# ============================================================
def write_wav(path, seconds, sample_fn, rate=44100):
    n = int(rate * seconds)
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            v = max(-1.0, min(1.0, sample_fn(i / rate)))
            frames += struct.pack('<h', int(v * 32000))
        w.writeframes(bytes(frames))


def make_sounds():
    rng = random.Random(1)
    files = {
        'vr_coin.wav': (0.15, lambda t: math.sin(2 * math.pi * (988 if t < 0.07 else 1319) * t) * 0.35 * (1 - t / 0.15)),
        'vr_crash.wav': (0.6, lambda t: (rng.random() * 2 - 1) * math.exp(-t * 7) * 0.7),
        # ثانية وحدة بالضبط وترددات صحيحة، فبيتكرر بدون قطع
        'vr_hum.wav': (1.0, lambda t: (math.sin(2 * math.pi * 55 * t) * 0.5 +
                                        math.sin(2 * math.pi * 110 * t) * 0.3 +
                                        math.sin(2 * math.pi * 220 * t) * 0.1) * 0.5),
    }
    for name, (dur, fn) in files.items():
        path = os.path.join(HERE, name)
        if not os.path.exists(path):
            write_wav(path, dur, fn)


# ============================================================
# 3) اللعبة
# ============================================================
class Obstacle:
    def __init__(self, entity, kind, x, z, w, y0, y1, d):
        self.entity = entity
        self.kind = kind
        self.minx, self.maxx = x - w / 2, x + w / 2
        self.miny, self.maxy = y0, y1
        self.minz, self.maxz = z - d / 2, z + d / 2


class Segment:
    def __init__(self, index):
        self.index = index
        self.z0 = index * SEG_LEN
        self.entities = []
        self.root = Entity()      # كل الأشكال الثابتة بتندمج بشكل واحد (أسرع بكتير)
        self.obstacles = []
        self.coins = []

    def destroy(self):
        for e in self.entities:
            destroy(e)
        destroy(self.root)
        for c in self.coins:
            destroy(c)


class Game:
    def __init__(self, tracker):
        self.tracker = tracker
        self.head_coupled = True
        self.practice = False      # وضع التدريب: بدون خسارة (زر P)
        self.head = Vec3(0, 0, 0)
        self.best = 0

        # المواد (الألوان)
        self.c_ground = color.hex('#4d4742')
        self.c_rail = color.hex('#9999a6')
        self.c_train = color.hex('#2673d9')
        self.c_window = color.hex('#f2f2b3')
        self.c_low = color.hex('#f2bf1a')
        self.c_high = color.hex('#e63333')
        self.c_coin = color.hex('#ffd91a')
        self.c_building = color.hex('#73808f')

        # اللاعب: جسم برتقالي، بينضغط وقت الانزلاق
        self.player = Entity()
        self.body = Entity(parent=self.player, model='cube', color=color.hex('#f2733a'),
                           scale=(PLAYER_HALF_W * 2, PLAYER_H, PLAYER_HALF_W * 2), y=PLAYER_H / 2)
        Entity(parent=self.body, model='sphere', color=color.hex('#ffd2a6'),
               scale=(0.9, 0.3, 0.9), y=0.65)   # راس صغير للشكل

        # الأصوات
        self.snd_coin = Audio('vr_coin.wav', autoplay=False, loop=False)
        self.snd_crash = Audio('vr_crash.wav', autoplay=False, loop=False)
        self.snd_hum = Audio('vr_hum.wav', autoplay=True, loop=True, volume=0)

        # الواجهة
        self.t_score = Text('', position=window.top_left + Vec2(0.03, -0.03), scale=1.6)
        self.t_info = Text('', position=window.top_left + Vec2(0.03, -0.09), scale=1)
        self.t_track = Text('', position=window.top_left + Vec2(0.03, -0.13), scale=0.9)
        self.t_head = Text('', position=window.top_left + Vec2(0.03, -0.165), scale=0.9)
        self.over_panel = Entity(parent=camera.ui, model='quad', color=color.rgba(0, 0, 0, 0.55),
                                 scale=(1.1, 0.32), y=0.04, enabled=False)
        self.t_over = Text('', origin=(0, 0), y=0.08, scale=3, color=color.white)
        self.t_over2 = Text('', origin=(0, 0), y=-0.03, scale=1.3)

        self.segments = []
        self.reset()

    # ---------- إعادة اللعب ----------
    def reset(self):
        for s in self.segments:
            s.destroy()
        self.segments = []
        self.next_index = 0

        self.x, self.y, self.z = 0.0, 0.0, 0.0
        self.vy = 0.0
        self.lane = 1
        self.speed = START_SPEED
        self.grounded = True
        self.sliding = False
        self.slide_timer = 0.0
        self.alive = True
        self.coins = 0
        self.over_time = 0.0
        self.set_slide_visual(False)
        self.t_over.text = ''
        self.t_over2.text = ''
        self.over_panel.enabled = False

        for _ in range(SEGS_AHEAD):
            self.spawn_segment()

    @property
    def distance(self):
        return int(max(0, self.z))

    @property
    def score(self):
        return self.distance + self.coins * 10

    # ---------- التحكم ----------
    def gesture(self, g):
        if not self.alive:
            if g == 'up' and time.time() - self.over_time > 1.0:
                self.reset()
            return
        if g == 'left':
            self.lane = max(0, self.lane - 1)
        elif g == 'right':
            self.lane = min(2, self.lane + 1)
        elif g == 'up':
            self.jump()
        elif g == 'down':
            self.slide()

    def jump(self):
        if not self.grounded:
            return
        if self.sliding:
            self.end_slide()
        self.vy = math.sqrt(JUMP_HEIGHT * -2 * GRAVITY)
        self.grounded = False

    def slide(self):
        if not self.grounded:
            self.vy = FAST_FALL       # بالهوا: نزول سريع
            return
        self.sliding = True
        self.slide_timer = SLIDE_TIME
        self.set_slide_visual(True)

    def end_slide(self):
        self.sliding = False
        self.set_slide_visual(False)

    def set_slide_visual(self, sliding):
        h = PLAYER_H / 2 if sliding else PLAYER_H
        self.body.scale_y = h
        self.body.y = h / 2

    @property
    def height(self):
        return PLAYER_H / 2 if self.sliding else PLAYER_H

    # ---------- بناء السكة ----------
    def box(self, seg, pos, scale, col):
        return Entity(parent=seg.root, model='cube', position=pos, scale=scale, color=col)

    def spawn_segment(self):
        seg = Segment(self.next_index)
        z0, L = seg.z0, SEG_LEN
        width = LANE * 3 + 2

        self.box(seg, (0, -0.25, z0 + L / 2), (width, 0.5, L), self.c_ground)
        for lane in range(3):
            x = (lane - 1) * LANE
            for dx in (-0.6, 0.6):
                self.box(seg, (x + dx, 0.05, z0 + L / 2), (0.1, 0.1, L), self.c_rail)

        # بنايات عالجنبين (ديكور)
        for side in (-1, 1):
            z = 0.0
            while z < L:
                h, w = random.uniform(4, 14), random.uniform(3, 5)
                shade = random.uniform(0.8, 1.15)
                c = color.rgba(min(1, self.c_building.r * shade), min(1, self.c_building.g * shade),
                               min(1, self.c_building.b * shade), 1)
                self.box(seg, (side * (width / 2 + 1.5 + w / 2), h / 2, z0 + z + 2.5),
                         (w, h, random.uniform(4, 6)), c)
                z += random.uniform(9, 13)

        if seg.index >= SAFE_SEGS:
            self.spawn_row(seg, z0 + 7)
            self.spawn_row(seg, z0 + 22)

        # دمج كل الصناديق بـ mesh واحد: بدل عشرات الأشكال، شكل واحد للقطعة كلها
        seg.root.combine()
        self.segments.append(seg)
        self.next_index += 1

    def spawn_row(self, seg, z):
        lanes = [0, 1, 2]
        random.shuffle(lanes)
        blocked = random.randint(1, 2)
        train_used = False
        for i in range(blocked):
            x = (lanes[i] - 1) * LANE
            if not train_used and random.random() < TRAIN_CHANCE:
                self.spawn_train(seg, x, z)
                train_used = True     # قطار واحد بالكتير بكل صف، فدايماً في مهرب
            elif random.random() < 0.5:
                self.spawn_low(seg, x, z)
            else:
                self.spawn_high(seg, x, z)
        if random.random() < COIN_CHANCE:
            x = (lanes[blocked] - 1) * LANE     # مسار فاضي
            for k in range(5):
                # قطعة نقدية: كرة مبططة بتلف حول حالها
                c = Entity(model='cube', position=(x, 0.9, z - 4 + k * 2),
                           scale=(0.55, 0.55, 0.12), color=self.c_coin)
                seg.coins.append(c)

    def spawn_train(self, seg, x, z):
        e = self.box(seg, (x, 1.3, z), (2, 2.6, 8), self.c_train)
        self.box(seg, (x - 1.01, 1.8, z), (0.02, 0.6, 7), self.c_window)
        self.box(seg, (x + 1.01, 1.8, z), (0.02, 0.6, 7), self.c_window)
        self.box(seg, (x, 1.8, z - 4.01), (1.4, 0.6, 0.02), self.c_window)
        seg.obstacles.append(Obstacle(e, 'train', x, z, 2, 0, 2.6, 8))

    def spawn_low(self, seg, x, z):
        # ارتفاعه متر: لازم تقفزي
        e = self.box(seg, (x, 0.5, z), (2, 1, 0.4), self.c_low)
        seg.obstacles.append(Obstacle(e, 'low', x, z, 2, 0, 1, 0.4))

    def spawn_high(self, seg, x, z):
        # العارضة من 1.3 لـ 1.9: لازم تنزلقي من تحتها
        e = self.box(seg, (x, 1.6, z), (2, 0.6, 0.4), self.c_high)
        self.box(seg, (x - 0.95, 0.65, z), (0.1, 1.3, 0.1), self.c_high)
        self.box(seg, (x + 0.95, 0.65, z), (0.1, 1.3, 0.1), self.c_high)
        seg.obstacles.append(Obstacle(e, 'high', x, z, 2, 1.3, 1.9, 0.4))

    # ---------- التصادم ----------
    def nearby_obstacles(self):
        for s in self.segments:
            if s.z0 - 10 < self.z < s.z0 + SEG_LEN + 10:
                yield from s.obstacles

    def ground_height(self, x, z, y):
        """الأرض = 0، أو سطح عائق إذا اللاعب فوقه (فيكي تركضي فوق القطار)."""
        h = 0.0
        for o in self.nearby_obstacles():
            if (o.minx - PLAYER_HALF_W < x < o.maxx + PLAYER_HALF_W and
                    o.minz - PLAYER_HALF_W < z < o.maxz + PLAYER_HALF_W and
                    y >= o.maxy - 0.3):
                h = max(h, o.maxy)
        return h

    def hit_obstacle(self):
        """تصادم من قدام أو من الجنب (مش من فوق)."""
        for o in self.nearby_obstacles():
            if (self.x + PLAYER_HALF_W > o.minx and self.x - PLAYER_HALF_W < o.maxx and
                    self.z + PLAYER_HALF_W > o.minz and self.z - PLAYER_HALF_W < o.maxz and
                    self.y + self.height > o.miny and self.y < o.maxy - 0.05):
                return True
        return False

    def die(self):
        if self.practice:
            return                     # وضع التدريب: منكمل بدون خسارة
        self.alive = False
        self.over_time = time.time()
        self.best = max(self.best, self.score)
        self.snd_crash.play()
        self.over_panel.enabled = True
        self.t_over.text = 'GAME OVER'
        self.t_over2.text = (f'Score: {self.score}     Best: {self.best}\n'
                             f'Swipe UP with your hand, or press R, to play again')

    # ---------- كل فريم ----------
    def update(self):
        dt = min(time.dt, 0.05)

        for g in self.tracker.pop_gestures():
            self.gesture(g)

        if self.alive:
            self.speed = min(MAX_SPEED, self.speed + ACCEL * dt)

            # الانتقال الناعم بين المسارات
            tx = (self.lane - 1) * LANE
            self.x += (tx - self.x) * min(1.0, 18 * dt)

            # الجاذبية والأرض
            self.vy += GRAVITY * dt
            new_y = self.y + self.vy * dt
            gh = self.ground_height(self.x, self.z, self.y)
            if new_y <= gh:
                new_y, self.vy, self.grounded = gh, 0.0, True
            else:
                self.grounded = False
            self.y = new_y

            if self.sliding:
                self.slide_timer -= dt
                if self.slide_timer <= 0:
                    self.end_slide()

            self.z += self.speed * dt

            if self.hit_obstacle():
                self.die()

            # القطع النقدية
            for s in self.segments:
                for c in s.coins[:]:
                    c.rotation_y += 180 * dt
                    if (abs(c.x - self.x) < 0.8 and abs(c.z - self.z) < 0.8 and
                            self.y < 1.2 and self.y + self.height > 0.4):
                        s.coins.remove(c)
                        destroy(c)
                        self.coins += 1
                        self.snd_coin.play()

            # قطع جديدة قدام، وحذف القديمة ورا
            while self.next_index * SEG_LEN < self.z + SEGS_AHEAD * SEG_LEN:
                self.spawn_segment()
            while self.segments and self.segments[0].z0 + SEG_LEN < self.z - 15:
                self.segments.pop(0).destroy()

        self.player.position = (self.x, self.y, self.z)
        self.update_spatial_audio()
        self.update_camera(dt)
        self.update_ui()

    # ---------- Spatial Audio ----------
    def update_spatial_audio(self):
        """أقرب قطار قدامك: كل ما قرّب بيعلى صوته، والـ balance بيقلك هو يمين ولا يسار."""
        best = None
        for o in self.nearby_obstacles():
            if o.kind != 'train':
                continue
            dz = (o.minz + o.maxz) / 2 - self.z
            if -5 < dz < 30:
                dx = (o.minx + o.maxx) / 2 - self.x
                d = math.hypot(dx, dz)
                if best is None or d < best[0]:
                    best = (d, dx)
        try:
            if best and self.alive:
                self.snd_hum.volume = max(0.0, 1 - best[0] / 30) * 0.8
                self.snd_hum.balance = max(-1.0, min(1.0, best[1] / 5))
            else:
                self.snd_hum.volume = 0
        except Exception:
            pass

    # ---------- Head-Coupled Perspective ----------
    def update_camera(self, dt):
        desired = Vec3(0, 0, 0)
        t = self.tracker
        if self.head_coupled and t.connected and t.face:
            hx, hy, hz = t.head
            depth = max(-1, min(1, (hz - NEUTRAL_FACE) / NEUTRAL_FACE))
            desired = Vec3(max(-1, min(1, hx)), max(-1, min(1, hy)), depth)
        k = 1 - math.exp(-6 * dt)
        self.head = lerp(self.head, desired, k)

        # الكاميرا بتلحق اللاعب، وبتتحرك مع الراس، بس اتجاهها ثابت (الشاشة شباك)
        cam_x = lerp(camera.x - self.head.x * HEAD_MOVE_X, self.x, 1 - math.exp(-8 * dt))
        camera.position = Vec3(cam_x + self.head.x * HEAD_MOVE_X,
                               CAM_OFFSET.y + self.head.y * HEAD_MOVE_Y,
                               self.z + CAM_OFFSET.z + self.head.z * HEAD_MOVE_Z)
        camera.rotation = (CAM_PITCH, 0, 0)

        # Off-Axis Projection: منزيح هرم الرؤية عكس حركة الراس، حتى يضل مركز الشاشة ثابت
        try:
            lens = camera.lens
            fs = lens.getFilmSize()
            if self.head_coupled:
                lens.setFilmOffset(-self.head.x * FRUSTUM_SHIFT * fs[0] / 2,
                                   -self.head.y * FRUSTUM_SHIFT * fs[1] / 2)
            else:
                lens.setFilmOffset(0, 0)
        except Exception:
            pass

    # ---------- الواجهة ----------
    def update_ui(self):
        t = self.tracker
        self.t_score.text = f'Score: {self.score}'
        self.t_info.text = f'Coins: {self.coins}    Distance: {self.distance} m'
        if t.connected:
            self.t_track.text = 'Hand tracking: ON' if t.hand else 'Hand tracking: hand not visible'
        else:
            self.t_track.text = 'Hand tracking: OFF  (run hand_head_tracker.py, or use the arrow keys)'
        self.t_head.text = f'Head-Coupled Perspective: {"ON" if self.head_coupled else "OFF"}   (press H)' + \
            ('      PRACTICE MODE (press P)' if self.practice else '')


# ============================================================
# 4) التشغيل
# ============================================================
make_sounds()

app = Ursina(title='VR Runner', borderless=False, development_mode=False)
window.color = SKY
for _w in ('fps_counter', 'entity_counter', 'collider_counter', 'exit_button'):
    try:
        getattr(window, _w).enabled = False
    except Exception:
        pass

# إضاءة حقيقية (ظل وضو على الأشكال) بدل الألوان المسطحة
if NICE_LIGHTING:
    try:
        from ursina.shaders import lit_with_shadows_shader
        Entity.default_shader = lit_with_shadows_shader
    except Exception:
        pass
camera.fov = 60

# تحديد اللعبة بـ 30 فريم بالثانية، حتى يضل في معالج كفاية لبرنامج تتبع الإيد
try:
    from panda3d.core import ClockObject
    _clk = ClockObject.getGlobalClock()
    _clk.setMode(ClockObject.MLimited)
    _clk.setFrameRate(30)
except Exception:
    pass
# نافذة متوسطة الحجم (أخف على كرت الشاشة)
try:
    window.size = Vec2(1024, 576)
    window.center_on_screen()
except Exception:
    pass
scene.fog_color = SKY
scene.fog_density = (30, 110)      # ضباب خطي: بيخبّي القطع الجديدة وبيعطي عمق

try:
    DirectionalLight(rotation=(50, -30, 0))
    AmbientLight(color=color.rgba(0.6, 0.6, 0.6, 1))
except Exception:
    pass

tracker = Tracker()
game = Game(tracker)


def update():
    game.update()


def input(key):
    if key in ('left arrow', 'a'):
        game.gesture('left')
    elif key in ('right arrow', 'd'):
        game.gesture('right')
    elif key in ('up arrow', 'w', 'space'):
        game.gesture('up')
    elif key in ('down arrow', 's'):
        game.gesture('down')
    elif key == 'p':
        game.practice = not game.practice
    elif key == 'h':
        game.head_coupled = not game.head_coupled
    elif key == 'r' and not game.alive:
        game.reset()
    elif key == 'escape':
        application.quit()


app.run()
