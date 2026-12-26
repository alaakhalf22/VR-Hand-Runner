"""
hand_head_tracker.py
المرحلة 1 من مشروع الحقائق الافتراضية: لعبة Runner بتتحكمي فيها بإيدك

شو بيعمل هالسكربت:
  1) بيفتح كاميرا اللابتوب
  2) بيتتبّع الإيد (MediaPipe Hands) وبيكتشف 4 حركات:
       left / right  -> تغيير المسار
       up            -> قفز
       down          -> انزلاق
  3) بيتتبّع الوجه (MediaPipe Face Detection) ليعرف وين الراس:
       x, y  -> موقع الراس قدام الشاشة (بين -1 و 1)
       z     -> قرب الراس من الشاشة (حجم الوجه)
     هاد منستخدمه بعدين بـ Unity لتقنية Head-Coupled Perspective
  4) بيبعت كل هالمعلومات لـ Unity عن طريق UDP بصيغة JSON

التشغيل:
  py -3.11 -m pip install mediapipe==0.10.21
  py -3.11 hand_head_tracker.py
  (للخروج: Esc أو q، أو سكّري النافذة من X، أو Ctrl+C بالـ terminal)
"""

import cv2
import json
import socket
import time
from collections import deque

import mediapipe as mp

# ---------------- الإعدادات ----------------
UDP_IP = "127.0.0.1"   # نفس اللابتوب
UDP_PORT = 5052        # Unity رح يسمع على هالبورت

CAMERA_INDEX = 0       # إذا ما اشتغلت الكاميرا جربي 1

# اكتشاف الحركة: كم لازم تتحرك الإيد (كنسبة من عرض/طول الصورة) وبأي مدة
SWIPE_WINDOW = 0.35    # ثانية: المدة اللي منقيس فيها الحركة
SWIPE_DIST_X = 0.11    # مسافة أفقية لازمة لاعتبارها يمين/يسار
SWIPE_DIST_Y = 0.10    # مسافة عمودية لازمة لاعتبارها قفز/انزلاق
COOLDOWN = 0.25        # ثانية: وقت انتظار بين حركة وحركة (حتى ما تتكرر)

HEAD_SMOOTH = 0.25     # تنعيم حركة الراس (0..1)، كل ما صغر صار أنعم وأبطأ
# --------------------------------------------


class SwipeDetector:
    """بيحفظ آخر مواقع للإيد وبيقرر إذا صار في سحبة (swipe) واضحة."""

    def __init__(self):
        self.history = deque()      # (time, x, y)
        self.last_gesture_time = 0.0

    def reset(self):
        self.history.clear()

    def update(self, t, x, y):
        self.history.append((t, x, y))
        # منشيل النقاط الأقدم من نافذة القياس
        while self.history and t - self.history[0][0] > SWIPE_WINDOW:
            self.history.popleft()

        if t - self.last_gesture_time < COOLDOWN or len(self.history) < 2:
            return None

        _, x0, y0 = self.history[0]
        dx = x - x0
        dy = y - y0   # بالصورة: y بيكبر لتحت

        gesture = None
        # منختار الاتجاه الأقوى (أفقي أو عمودي)
        if abs(dx) > abs(dy):
            if dx > SWIPE_DIST_X:
                gesture = "right"
            elif dx < -SWIPE_DIST_X:
                gesture = "left"
        else:
            if dy < -SWIPE_DIST_Y:
                gesture = "up"
            elif dy > SWIPE_DIST_Y:
                gesture = "down"

        if gesture:
            self.last_gesture_time = t
            self.reset()   # منبلّش من جديد بعد كل حركة
        return gesture


def palm_center(hand_landmarks):
    """مركز الكف = متوسط المعصم وقواعد الأصابع (أثبت من رأس إصبع واحد)."""
    ids = [0, 5, 9, 13, 17]
    xs = [hand_landmarks.landmark[i].x for i in ids]
    ys = [hand_landmarks.landmark[i].y for i in ids]
    return sum(xs) / len(ids), sum(ys) / len(ids)


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    cap = cv2.VideoCapture(CAMERA_INDEX)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 320)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 240)
    if not cap.isOpened():
        print("ما قدرت افتح الكاميرا. جربي تغيري CAMERA_INDEX لـ 1")
        return

    mp_hands = mp.solutions.hands
    mp_face = mp.solutions.face_detection
    mp_draw = mp.solutions.drawing_utils

    hands = mp_hands.Hands(
        max_num_hands=1,
        model_complexity=0,              # أسرع موديل، مناسب للألعاب
        min_detection_confidence=0.6,
        min_tracking_confidence=0.5,
    )
    face = mp_face.FaceDetection(model_selection=0, min_detection_confidence=0.6)

    swipe = SwipeDetector()
    head = [0.0, 0.0, 0.0]               # x, y, z بعد التنعيم
    gesture_id = 0                       # رقم بيزيد مع كل حركة، حتى Unity ما يفوّت ولا يكرر
    last_gesture = None
    last_gesture_show = 0.0
    prev_t = time.time()
    frame_no = 0
    last_face = None

    print(f"عم ابعت البيانات على {UDP_IP}:{UDP_PORT}  -  اضغطي q للخروج")

    while True:
        ok, frame = cap.read()
        if not ok:
            break

        # نقلب الصورة متل المراية، حتى يمين إيدك يطلع يمين بالشاشة
        frame = cv2.flip(frame, 1)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        t = time.time()

        # ---------- الإيد ----------
        hand_res = hands.process(rgb)
        hand_visible = False
        if hand_res.multi_hand_landmarks:
            hand_visible = True
            lm = hand_res.multi_hand_landmarks[0]
            mp_draw.draw_landmarks(frame, lm, mp_hands.HAND_CONNECTIONS)
            px, py = palm_center(lm)
            g = swipe.update(t, px, py)
            if g:
                gesture_id += 1
                last_gesture = g
                last_gesture_show = t
                print("حركة:", g)
        else:
            swipe.reset()

        # ---------- الراس ----------
        # الراس: كل فريمين مرة، حتى يضل المعالج فاضي للإيد واللعبة
        frame_no += 1
        if frame_no % 2 == 0:
            face_res = face.process(rgb)
            last_face = face_res.detections[0] if face_res.detections else None
        face_visible = False
        if last_face is not None:
            face_visible = True
            box = last_face.location_data.relative_bounding_box
            cx = box.xmin + box.width / 2
            cy = box.ymin + box.height / 2
            # نحولها لمجال -1..1 (المركز = 0)، و y لفوق = موجب
            hx = (cx - 0.5) * 2
            hy = -(cy - 0.5) * 2
            hz = box.width                     # كل ما قربتي من الشاشة بيكبر
            head[0] += (hx - head[0]) * HEAD_SMOOTH
            head[1] += (hy - head[1]) * HEAD_SMOOTH
            head[2] += (hz - head[2]) * HEAD_SMOOTH

            h, w = frame.shape[:2]
            cv2.rectangle(
                frame,
                (int(box.xmin * w), int(box.ymin * h)),
                (int((box.xmin + box.width) * w), int((box.ymin + box.height) * h)),
                (255, 200, 0), 2,
            )

        # ---------- الإرسال لـ Unity ----------
        msg = {
            "gid": gesture_id,
            "gesture": last_gesture,
            "hand": hand_visible,
            "face": face_visible,
            "head": [round(v, 4) for v in head],
        }
        sock.sendto(json.dumps(msg).encode("utf-8"), (UDP_IP, UDP_PORT))

        # ---------- العرض ----------
        fps = 1.0 / max(t - prev_t, 1e-6)
        prev_t = t
        frame = cv2.resize(frame, (640, 480))   # نكبّر الصورة للعرض بس (المعالجة صارت على صورة صغيرة)
        cv2.putText(frame, f"FPS: {fps:.0f}", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
        cv2.putText(frame, f"Head: x={head[0]:+.2f} y={head[1]:+.2f} z={head[2]:.2f}",
                    (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 200, 0), 2)
        if last_gesture and t - last_gesture_show < 0.6:
            cv2.putText(frame, last_gesture.upper(), (230, 250),
                        cv2.FONT_HERSHEY_SIMPLEX, 2.0, (0, 0, 255), 4)

        cv2.imshow("VR Runner - Tracker", frame)
        key = cv2.waitKey(1) & 0xFF
        # الخروج: q أو Esc (Esc بيشتغل حتى لو الكيبورد عربي)
        if key in (ord("q"), ord("Q"), 27):
            break
        # الخروج كمان إذا سكّرتي النافذة من زر X
        if cv2.getWindowProperty("VR Runner - Tracker", cv2.WND_PROP_VISIBLE) < 1:
            break

    cap.release()
    cv2.destroyAllWindows()
    hands.close()
    face.close()


if __name__ == "__main__":
    main()
