// Observe only the named region. A pair can include elements mounted during the action.
export function beginObservation({ scope, targets }) {
  if (!Array.isArray(targets) || !targets.length || targets.length > 12)
    throw new Error("Provide 1–12 transition target selectors");
  const root = scope ? document.querySelector(scope) : document.body;
  if (scope && document.querySelectorAll(scope).length > 1) throw new Error("Ambiguous transition scope");
  if (!root) throw new Error("Missing transition scope");
  const start = performance.now();
  const frames = [];
  const seen = new Set();
  let sampleId;
  let error;
  function sample() {
    if (!root.isConnected) {
      error = "Transition scope was replaced";
      return;
    }
    const boxes = targets.map(selector => {
      const matches = root.querySelectorAll(selector);
      if (matches.length > 1) error = "Ambiguous target: " + selector;
      const element = matches[0];
      if (!element) return null;
      seen.add(selector);
      const rect = element.getBoundingClientRect();
      const rendered = element.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
      const x = rect.left + rect.width / 2;
      const y = rect.top + rect.height / 2;
      const hit = document.elementFromPoint(x, y);
      return {
        x: Math.round(rect.left), y: Math.round(rect.top),
        right: Math.round(rect.right), bottom: Math.round(rect.bottom),
        visible: rendered && rect.width > 0 && rect.height > 0,
        hit: Boolean(hit && element.contains(hit)), focused: element.contains(document.activeElement),
      };
    });
    frames.push({ ms: Math.round(performance.now() - start), boxes });
    if (frames.length >= 600) error = "Transition sample limit reached";
    if (!error) sampleId = requestAnimationFrame(sample);
  }
  sample();
  window.__finishHygieneObservation = () => {
    cancelAnimationFrame(sampleId);
    delete window.__finishHygieneObservation;
    if (error) throw new Error(error);
    for (const target of targets) if (!seen.has(target)) throw new Error("Missing target: " + target);
    return frames;
  };
}

export function summarizeTransition(name, targets, frames) {
  const signals = new Map();
  function record(label, ms) {
    const signal = signals.get(label) || { label, firstMs: ms, samples: 0 };
    signal.lastMs = ms;
    signal.samples++;
    signals.set(label, signal);
  }
  for (const [index, { ms, boxes }] of frames.entries()) {
    for (const [i, box] of boxes.entries()) {
      const previous = frames[index - 1]?.boxes[i];
      if (previous?.focused && !box?.focused) record("Focus left " + targets[i], ms);
      if (previous?.visible && !box?.visible && frames[index + 1]?.boxes[i]?.visible)
        record("Single-frame disappearance " + targets[i], ms);
      if (!box) continue;
      if (!box.visible && box.hit) record("Invisible hit target " + targets[i], ms);
      if (!box.visible) continue;
      if (previous?.visible && Math.hypot(previous.x - box.x, previous.y - box.y) >= 2)
        record("Movement " + targets[i], ms);
      if (!previous?.visible && index > 0 && frames[index + 1] && !frames[index + 1].boxes[i]?.visible)
        record("Single-frame appearance " + targets[i], ms);
      for (let j = 0; j < i; j++) {
        const peer = boxes[j];
        if (!peer?.visible) continue;
        if (Math.min(box.right, peer.right) > Math.max(box.x, peer.x) &&
            Math.min(box.bottom, peer.bottom) > Math.max(box.y, peer.y))
          record("Overlap " + targets[j] + " / " + targets[i], ms);
      }
    }
  }
  return { name, targets, frames, signals: [...signals.values()] };
}
