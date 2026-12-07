import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { useVoiceRecorder } from "@/hooks/useVoiceRecorder";

const originalMediaDevices = Object.getOwnPropertyDescriptor(navigator, "mediaDevices");

afterEach(() => {
  vi.unstubAllGlobals();
  if (originalMediaDevices) Object.defineProperty(navigator, "mediaDevices", originalMediaDevices);
  else Reflect.deleteProperty(navigator, "mediaDevices");
});

function pendingMicrophone() {
  let grant!: (stream: MediaStream) => void;
  const stopTrack = vi.fn();
  const request = vi.fn(() => new Promise<MediaStream>((resolve) => { grant = resolve; }));
  const createRecorder = vi.fn();
  vi.stubGlobal("MediaRecorder", createRecorder);
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: request },
  });

  return {
    request,
    createRecorder,
    stopTrack,
    allow: () => grant({ getTracks: () => [{ stop: stopTrack }] } as unknown as MediaStream),
  };
}

it("opens one permission request and releases the microphone if it was cancelled", async () => {
  const microphone = pendingMicrophone();
  const { result } = renderHook(() => useVoiceRecorder(vi.fn()));
  act(() => {
    void result.current.start();
    void result.current.start();
  });
  expect(microphone.request).toHaveBeenCalledOnce();
  expect(result.current.state).toBe("requesting");

  act(() => result.current.toggle());
  expect(result.current.state).toBe("idle");
  await act(async () => microphone.allow());
  expect(microphone.stopTrack).toHaveBeenCalledOnce();
  expect(microphone.createRecorder).not.toHaveBeenCalled();
});

it("releases a late microphone permission when the composer closes", async () => {
  const microphone = pendingMicrophone();
  const { result, unmount } = renderHook(() => useVoiceRecorder(vi.fn()));
  act(() => result.current.toggle());
  unmount();
  await act(async () => microphone.allow());
  expect(microphone.stopTrack).toHaveBeenCalledOnce();
  expect(microphone.createRecorder).not.toHaveBeenCalled();
});

it("discards a pending microphone request when its composer becomes hidden", async () => {
  const microphone = pendingMicrophone();
  const { result, rerender } = renderHook(({ active }) => useVoiceRecorder(vi.fn(), active), {
    initialProps: { active: true },
  });
  act(() => result.current.toggle());
  rerender({ active: false });
  expect(result.current.state).toBe("idle");
  await act(async () => microphone.allow());
  expect(microphone.stopTrack).toHaveBeenCalledOnce();
  expect(microphone.createRecorder).not.toHaveBeenCalled();
});
