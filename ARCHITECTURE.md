# Architecture and anonymized event contract

```text
Webcam frames → MediaPipe (browser RAM) → derived rules → encrypted SQLite event → Flask dashboard
                    │                         │
                    └─ no upload/storage       └─ timestamp + type + confidence only
```

The privacy boundary is the browser: raw frames and MediaPipe face/hand/pose landmarks never cross it. Flask rejects client supplied descriptions, landmarks, images, names, and arbitrary event types.

## Signal set and explainable rules

| Signal | Local derivation | First rule | Caveat |
|---|---|---|---|
| Head-orientation proxy | Nose position relative to eye midpoint | off-centre for >3 sec | Not literal eye tracking; may reflect seating/camera placement. |
| Second face | MediaPipe detects more than one face | any second face | A nearby student or poster can cause a flag. |
| Hand movement | frame-to-frame wrist displacement | normalized movement >0.16 | Writing, stretching and adjustment are normal alternatives. |
| Pose absence | missing pose landmarks | >5 sec | Lighting, occlusion and camera framing are common causes. |
| Face absent | no face landmarks | >3 sec | May simply be an off-centre camera or the person leaning away. |
| Possible eye/mouth occlusion | local contrast around face-landmark regions versus short calibration baseline | texture low for >1.5 sec | Low-confidence heuristic only; glasses, masks, lighting and motion can trigger it. |
| Phone/device (stretch) | local object detector | high-confidence phone class | Add only after measured false-positive testing. |

Rules are deliberately simple and explainable. A future lightweight classifier can consume short-lived, session-local feature windows only after it is evaluated for error rates and bias; it must complement, not replace, rule explanations.

## Event schema

Only this JSON crosses browser → Flask:

```json
{"event_type":"gaze_off_screen","confidence":0.61}
```

Flask adds the UTC timestamp and server-owned generic explanation, encrypts that explanation, and persists `{id, created_at, event_type, confidence, review_status, reviewed_by, reviewed_at}`. It never receives a frame, landmark coordinates, identity, audio, seat ID, or device fingerprint.

## Sessions and dashboard aggregates

The proctor starts an anonymous session with a classroom/demo label, never a student name or roll number. Each event is linked to that session. The dashboard displays only aggregate flag counts by type for the active session, plus the human-review queue. A session must be ended after monitoring stops.
