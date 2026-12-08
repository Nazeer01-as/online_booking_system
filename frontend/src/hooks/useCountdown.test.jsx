import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fmtClock, useCountdown } from "./useCountdown.js";

describe("fmtClock", () => {
  it("formats seconds as MM:SS", () => {
    expect(fmtClock(0)).toBe("00:00");
    expect(fmtClock(5)).toBe("00:05");
    expect(fmtClock(119)).toBe("01:59");
    expect(fmtClock(600)).toBe("10:00");
  });
});

describe("useCountdown", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("counts down and calls onExpire once at zero", () => {
    const onExpire = vi.fn();
    const { result } = renderHook(
      ({ secs, key }) => useCountdown(secs, key, onExpire),
      { initialProps: { secs: 3, key: "hold-1" } }
    );

    expect(result.current).toBe(3);

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(result.current).toBe(2);
    expect(onExpire).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(2500);
    });
    expect(result.current).toBe(0);
    expect(onExpire).toHaveBeenCalledTimes(1);

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(onExpire).toHaveBeenCalledTimes(1);
  });

  it("resets when resetKey changes", () => {
    const onExpire = vi.fn();
    const { result, rerender } = renderHook(
      ({ secs, key }) => useCountdown(secs, key, onExpire),
      { initialProps: { secs: 2, key: "hold-a" } }
    );

    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(result.current).toBe(1);

    rerender({ secs: 5, key: "hold-b" });
    expect(result.current).toBe(5);
    expect(onExpire).not.toHaveBeenCalled();
  });
});
