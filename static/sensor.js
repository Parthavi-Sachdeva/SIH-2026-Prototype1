// Browser-only sensing: no frame, landmark, image, or biometric identifier is sent to Flask.
const MODEL_ROOT = 'https://storage.googleapis.com/mediapipe-models';
const WASM_ROOT = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm';
let stream, faceLandmarker, poseLandmarker, handLandmarker, running = false;
let offCenterSince = null, missingPoseSince = null, faceMissingSince = null, lastHand = null;
let eyeBaseline = null, mouthBaseline = null, eyesLowSince = null, mouthLowSince = null;
const lastSent = new Map();

const video = () => document.querySelector('#sensor-video');
const status = text => document.querySelector('#sensor-status').textContent = text;
const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const contrastCanvas = document.createElement('canvas');
const regionContrast = (landmarks, indices, padding = .015) => {
  const selected = indices.map(index => landmarks[index]);
  const xs = selected.map(point => point.x), ys = selected.map(point => point.y);
  const minX = Math.max(0, Math.min(...xs) - padding), maxX = Math.min(1, Math.max(...xs) + padding);
  const minY = Math.max(0, Math.min(...ys) - padding), maxY = Math.min(1, Math.max(...ys) + padding);
  const width = Math.max(2, Math.round((maxX - minX) * video().videoWidth));
  const height = Math.max(2, Math.round((maxY - minY) * video().videoHeight));
  contrastCanvas.width = width; contrastCanvas.height = height;
  const context = contrastCanvas.getContext('2d', {willReadFrequently:true});
  context.drawImage(video(), Math.round(minX * video().videoWidth), Math.round(minY * video().videoHeight), width, height, 0, 0, width, height);
  const pixels = context.getImageData(0, 0, width, height).data;
  let sum = 0, sumSquares = 0, count = 0;
  for (let i = 0; i < pixels.length; i += 4) { const gray = .2126 * pixels[i] + .7152 * pixels[i+1] + .0722 * pixels[i+2]; sum += gray; sumSquares += gray * gray; count++; }
  return Math.sqrt(Math.max(0, sumSquares / count - (sum / count) ** 2));
};
const occlusionRule = (value, baseline, setBaseline, since, setSince, eventType, timestamp) => {
  if (baseline === null) { setBaseline(value); return; }
  // Update only when texture looks normal; the baseline and raw image data stay in the browser.
  if (value > baseline * .65) setBaseline(baseline * .96 + value * .04);
  if (value < baseline * .45) setSince(since ?? timestamp); else setSince(null);
  if (since && timestamp - since > 1500) maybeSend(eventType, .42);
};
const maybeSend = async (event_type, confidence) => {
  const last = lastSent.get(event_type) || 0;
  if (Date.now() - last < 12000) return;
  lastSent.set(event_type, Date.now());
  await fetch('/api/events/client', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({event_type, confidence})});
};

async function loadModels() {
  const vision = await import('https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14');
  const files = await vision.FilesetResolver.forVisionTasks(WASM_ROOT);
  // CPU is slower but works on ordinary classroom/demo laptops without a GPU dependency.
  const base = {delegate: 'CPU'};
  faceLandmarker = await vision.FaceLandmarker.createFromOptions(files, {baseOptions:{...base, modelAssetPath:`${MODEL_ROOT}/face_landmarker/face_landmarker/float16/latest/face_landmarker.task`}, runningMode:'VIDEO', numFaces:2, minFaceDetectionConfidence:.6});
  poseLandmarker = await vision.PoseLandmarker.createFromOptions(files, {baseOptions:{...base, modelAssetPath:`${MODEL_ROOT}/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task`}, runningMode:'VIDEO', numPoses:1});
  handLandmarker = await vision.HandLandmarker.createFromOptions(files, {baseOptions:{...base, modelAssetPath:`${MODEL_ROOT}/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task`}, runningMode:'VIDEO', numHands:2});
}

function process(timestamp) {
  if (!running) return;
  const frameTime = performance.now();
  const faces = faceLandmarker.detectForVideo(video(), frameTime).faceLandmarks;
  const poses = poseLandmarker.detectForVideo(video(), frameTime).landmarks;
  const hands = handLandmarker.detectForVideo(video(), frameTime).landmarks;
  if (faces.length > 1) maybeSend('second_face', .8);
  if (!faces.length) faceMissingSince ??= timestamp; else faceMissingSince = null;
  if (faceMissingSince && timestamp - faceMissingSince > 3000) maybeSend('face_absent', .7);
  if (faces.length === 1) {
    const points = faces[0], nose = points[1], leftEye = points[33], rightEye = points[263];
    // A transparent head-orientation proxy, not eye tracking or an identity measurement.
    const centre = (leftEye.x + rightEye.x) / 2;
    const normalizedOffset = Math.abs(nose.x - centre) / Math.max(distance(leftEye, rightEye), .01);
    if (normalizedOffset > .33) offCenterSince ??= timestamp; else offCenterSince = null;
    if (offCenterSince && timestamp - offCenterSince > 3000) maybeSend('gaze_off_screen', Math.min(.85, normalizedOffset));
    // These are local texture changes around landmark-defined regions, never uploaded pixels.
    const eyes = (regionContrast(points, [33, 133, 159, 145]) + regionContrast(points, [263, 362, 386, 374])) / 2;
    const mouth = regionContrast(points, [61, 291, 13, 14], .025);
    occlusionRule(eyes, eyeBaseline, value => eyeBaseline = value, eyesLowSince, value => eyesLowSince = value, 'possible_eye_occlusion', timestamp);
    occlusionRule(mouth, mouthBaseline, value => mouthBaseline = value, mouthLowSince, value => mouthLowSince = value, 'possible_mouth_occlusion', timestamp);
  } else offCenterSince = null;
  if (!poses.length) missingPoseSince ??= timestamp; else missingPoseSince = null;
  if (missingPoseSince && timestamp - missingPoseSince > 5000) maybeSend('posture_absent', .45);
  if (hands.length) {
    const wrist = hands[0][0];
    if (lastHand && distance(wrist, lastHand) > .16) maybeSend('rapid_hand_movement', .45);
    lastHand = wrist;
  } else lastHand = null;
  requestAnimationFrame(process);
}

window.startBrowserSensor = async () => {
  if (running) return;
  try {
    const session = await (await fetch('/api/session')).json();
    if (!session.active_session_id) throw new Error('Start an anonymous exam session first.');
    status('Loading local browser models…');
    await loadModels();
    stream = await navigator.mediaDevices.getUserMedia({video:{width:640,height:480}, audio:false});
    video().srcObject = stream; video().classList.remove('hidden'); await video().play();
    running = true; status('Running locally — no frames leave this browser'); requestAnimationFrame(process);
  } catch (error) { status(`Could not start: ${error.message}`); stopBrowserSensor(); }
};
window.stopBrowserSensor = () => {
  running = false; stream?.getTracks().forEach(track => track.stop()); stream = null;
  eyeBaseline = mouthBaseline = null; eyesLowSince = mouthLowSince = faceMissingSince = null;
  video().classList.add('hidden'); status('Stopped');
};
