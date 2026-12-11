/**
 * Ported from https://www.interior.dev/docs/reading-progress (MIT).
 * Spring FILL matches the source: stiffness 210, damping 34, mass 0.9.
 * prefers-reduced-motion jumps to the value; the bar is never hidden.
 * Progress is quantized to 24 steps, same as the component default.
 */

const FILL = { stiffness: 210, damping: 34, mass: 0.9 };
const STEPS = 24;

function reducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function springTo(from, to, onUpdate, reduced) {
  if (reduced || Math.abs(to - from) < 0.0008) {
    onUpdate(to);
    return { cancel() {} };
  }
  let x = from;
  let v = 0;
  let last = performance.now();
  let frame = 0;
  const step = (now) => {
    const dt = Math.min(0.032, (now - last) / 1000);
    last = now;
    const force = -FILL.stiffness * (x - to) - FILL.damping * v;
    v += (force / FILL.mass) * dt;
    x += v * dt;
    if (Math.abs(x - to) < 0.001 && Math.abs(v) < 0.01) {
      onUpdate(to);
      return;
    }
    onUpdate(x);
    frame = requestAnimationFrame(step);
  };
  frame = requestAnimationFrame(step);
  return {
    cancel() {
      if (frame) cancelAnimationFrame(frame);
    },
  };
}

export function initReadingProgress() {
  const track = document.createElement("div");
  track.className = "cha-reading";
  track.setAttribute("role", "progressbar");
  track.setAttribute("aria-label", "Reading progress");
  track.setAttribute("aria-valuemin", "0");
  track.setAttribute("aria-valuemax", String(STEPS));
  track.setAttribute("aria-valuenow", "0");
  track.setAttribute("aria-valuetext", "0% read");
  const fill = document.createElement("div");
  fill.className = "cha-reading-fill";
  track.appendChild(fill);
  document.body.appendChild(track);

  let step = 0;
  let current = 0;
  let running = null;

  const paint = (value) => {
    current = value;
    fill.style.transform = `scaleX(${value})`;
  };

  const read = () => {
    const doc = document.documentElement;
    const viewport = window.innerHeight;
    const travel = doc.scrollHeight - viewport;
    if (travel <= 48) {
      track.hidden = true;
      return;
    }
    track.hidden = false;
    const ratio = Math.min(1, Math.max(0, window.scrollY / travel));
    const next = Math.round(ratio * STEPS);
    if (next === step) return;
    step = next;
    const progress = step / STEPS;
    const percent = Math.round(progress * 100);
    track.setAttribute("aria-valuenow", String(step));
    track.setAttribute("aria-valuetext", `${percent}% read`);
    if (running) running.cancel();
    running = springTo(current, progress, paint, reducedMotion());
  };

  let frame = 0;
  const schedule = () => {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      read();
    });
  };
  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule);
  read();
}
