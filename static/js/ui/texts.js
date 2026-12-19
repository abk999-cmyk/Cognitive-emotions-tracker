// Labels and the short honest explanations shown in tooltips and Settings → About.

export const ESTIMATES = [
  {
    key: "arousal", label: "Arousal / stress", color: "var(--arousal)", hex: "#ff8a5b",
    tip: "How activated your body and voice look compared with your usual: webcam pulse, voice pitch and loudness, head movement, blink rate. It rises with stress, but also with excitement, exercise or coffee.",
  },
  {
    key: "effort", label: "Mental effort", color: "var(--effort)", hex: "#7aa2ff",
    tip: "Signs of concentration compared with your usual: fewer blinks, gaze steady on the screen, less head movement, more typing (if desk activity is on). Shown in studies at the group level; weak for any single moment.",
  },
  {
    key: "fatigue", label: "Fatigue", color: "var(--fatigue)", hex: "#b08cff",
    tip: "Drowsiness signs compared with your usual: eye closure (PERCLOS), long blinks, yawns, head drops, and your last reaction test (for 30 min). PERCLOS is validated on research cameras, not webcams, and misses mild tiredness.",
  },
  {
    key: "attention", label: "Attention", color: "var(--attention)", hex: "#4fd1c5",
    tip: "Share of the last 10 seconds your face was in view and turned towards the screen (head pose and eye direction). It says where you're facing, not what you're thinking about.",
  },
  {
    key: "valence", label: "Expression", color: "var(--valence)", hex: "#ffd166",
    tip: "Your facial expression compared with your usual resting face: smile and cheek raise vs brow lowering, lip press, frown and nose wrinkle. This is expression, not felt emotion: people often feel one thing and show another.",
  },
];

export const TIPS = {
  emotion: "One word combining expression with arousal, both compared with your usual. It describes how you look and how activated you seem, not what you feel: faces and heartbeats don't map reliably onto named emotions.",
  lie: "It learns how this person normally talks and looks for ~20 s, then watches for changes people associate with lying: higher or wobblier pitch, pauses, a long silence before answering, talking faster or slower, blink changes, looking away, lip pressing, facial tension, fidgeting and a faster webcam pulse. Lots of cues moving together pushes it toward Lie, calmer than usual toward Truth, and mixed cues or a poor signal give Unclear.",
};

export const RAW_ROWS = [
  { key: "hr", label: "Pulse (webcam)", unit: "bpm", nd: 0, z: "hr" },
  { key: "blink_rate", label: "Blinks", unit: "/min", nd: 0, z: "blink_rate" },
  { key: "blink_dur", label: "Blink duration", unit: "ms", nd: 0, z: "blink_dur" },
  { key: "perclos", label: "Eye closure (PERCLOS)", unit: "%", nd: 1, z: "perclos" },
  { key: "long_blinks", label: "Long blinks", unit: "/5 min", nd: 1, z: "long_blinks" },
  { key: "yawns", label: "Yawns", unit: "/5 min", nd: 1, z: "yawns" },
  { key: "nods", label: "Head drops", unit: "/5 min", nd: 1, z: "nods" },
  { sep: true },
  { key: "face_present", label: "Face in view", unit: "%", nd: 0, scale: 100 },
  { key: "off_screen", label: "Looking away", unit: "%", nd: 0, scale: 100, z: "off_screen" },
  { key: "head_motion", label: "Head movement", unit: "", nd: 1, scale: 1000, z: "head_motion" },
  { sep: true },
  { key: "f0_hz", label: "Voice pitch", unit: "Hz", nd: 0, z: "f0_st" },
  { key: "loudness", label: "Loudness", unit: "dB", nd: 0, z: "loudness" },
  { key: "speaking", label: "Speaking", unit: "%", nd: 0, scale: 100 },
  { sep: true },
  { key: "smile", label: "Smile (AU12-like)", bar: true, z: "smile" },
  { key: "brow_lower", label: "Brow lower (AU4-like)", bar: true, z: "brow_lower" },
  { key: "lip_press", label: "Lip press (AU24-like)", bar: true, z: "lip_press" },
  { key: "brow_raise", label: "Brow raise (AU1-like)", bar: true, z: "brow_raise" },
  { sep: true, desk: true },
  { key: "keys_pm", label: "Keystrokes", unit: "/min", nd: 0, z: "keys_pm", desk: true },
  { key: "clicks_pm", label: "Clicks", unit: "/min", nd: 0, z: "clicks_pm", desk: true },
];

export const ABOUT = [
  ["Everything is relative to you", "Each signal is compared with your own running baseline: a long-term one that builds over hours of use and persists between sessions, and until that is ready, the current session's first minutes. 50 on a card means \"your usual\"; levels are typical (within 1 SD), elevated (1–2 SD) or high (over 2 SD). Optional: record a 2-minute calm baseline."],
  ["Arousal / stress", "Weighted average of z-scores: webcam pulse (×1, only when the pulse signal is clean), voice pitch (×0.5) and loudness (×0.3) while you talk, head movement (×0.4), blink rate (×0.3), brow lowering (×0.2), typing (×0.2). Heart-rate stress scores barely overlap with felt stress in real-life studies, so treat this as \"activation\"."],
  ["Mental effort", "Blink suppression (×0.7), steady on-screen gaze (×0.6), stillness (×0.4), typing (×0.5), pulse (×0.3), brow lowering (×0.3). Blink rate tracks task type more than difficulty on webcams."],
  ["Fatigue", "PERCLOS (×1), long blinks 0.5–2 s (×0.7), blink duration (×0.5), yawns (×0.6), head drops (×0.6), last reaction test (×1, for 30 min). Eye closure is normalised to your own open/closed eye levels."],
  ["Attention", "Not baseline-relative: the share of the last 10 s with your face in view × turned within 20° of your usual screen pose and eyes not far to a side."],
  ["Expression", "Smile and cheek raise (positive) minus brow lowering, lip press, lip-corner pull-down, nose wrinkle and squint, all vs your resting face. MediaPipe blendshapes, which resemble facial action units (AU12, AU6, AU4, AU24, AU15, AU9, AU7) but aren't certified AU codes."],
  ["Readout", "Arousal × expression quadrant (tense/stressed-looking, excited, content/calm, low/flat), plus frustrated-looking (brow lowering or lip press up), tired, keyed up, pleased/displeased-looking or neutral."],
  ["Webcam pulse", "POS algorithm (Wang et al. 2017) on forehead and cheek skin colour, 12-second window. Hidden while you move or talk, and never used for heart-rate variability: webcam pulse is ~6–17 bpm off in published tests and can't time single beats."],
  ["Confidence dots", "How much of an estimate's evidence is present right now, times the signals' quality and how established your baseline is."],
  ["What's stored", "5-second averages of these numbers in data/tracker.db, reaction tests and baselines. No video, audio, keystrokes or lie-meter readings. Delete everything in Settings → Data."],
];
