import { useEffect, useRef, useState } from "react";

/**
 * Visual countdown only. The backend DB clock is the authority on expiry.
 *
 * We take `remainingSeconds` as computed by the SERVER at response time and count down on the
 * browser's monotonic clock (performance.now), so a wrong/misconfigured device clock can't
 * make the timer lie. `onExpire` fires once at zero; callers then re-sync with the server.
 */
export function useCountdown(remainingSeconds, resetKey, onExpire) {
  const [left, setLeft] = useState(remainingSeconds ?? 0);
  const deadline = useRef(0);
  const fired = useRef(false);
  const cb = useRef(onExpire);
  cb.current = onExpire;

  useEffect(() => {
    if (remainingSeconds == null) return;
    deadline.current = performance.now() + remainingSeconds * 1000;
    fired.current = false;
    setLeft(remainingSeconds);
    const tick = () => {
      const s = Math.max(0, Math.ceil((deadline.current - performance.now()) / 1000));
      setLeft(s);
      if (s === 0 && !fired.current) {
        fired.current = true;
        cb.current?.();
      }
    };
    const id = setInterval(tick, 250);
    return () => clearInterval(id);
  }, [remainingSeconds, resetKey]);

  return left;
}

export const fmtClock = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
