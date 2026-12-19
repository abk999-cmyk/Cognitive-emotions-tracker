// A steady clock that keeps ticking when the tab is in the background.
// Browsers throttle timers on hidden pages (to 1/s, later 1/min), but not timers
// inside a dedicated worker, nor the messages it posts back. The page uses these
// ticks to keep processing camera frames while you work in other windows.
let timer = null;
self.onmessage = (e) => {
  if (timer) clearInterval(timer);
  timer = null;
  const fps = e.data && e.data.fps;
  if (fps) timer = setInterval(() => self.postMessage(performance.now()), 1000 / fps);
};
