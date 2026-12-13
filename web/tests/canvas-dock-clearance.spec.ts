import { describe, expect, it } from "vitest";

import { CANVAS_DOCK_CLEARANCE, cardSize, clampToStage, groupPositions } from "../features/learner-studio/canvas/scatter-layout";

describe("canvas dock clearance", () => {
  it("keeps a focused new card's measured bottom above the floating dock", () => {
    const stage = { w: 1050, h: 840 };
    const hero = { w: 440, h: 240 };
    const camera = { x: stage.w / 2, y: stage.h / 2 + 8, s: 0.92 };
    const measuredHeight = 260;
    const positions = groupPositions([{ id: "new", kind: "note", height: measuredHeight }], stage, hero, camera);

    expect(positions.new).toBeDefined();
    const centerY = positions.new.y * camera.s + camera.y;
    const bottom = centerY + measuredHeight * camera.s / 2;
    expect(bottom).toBeLessThanOrEqual(stage.h - 84);
  });

  it("keeps the default card boundary above the floating dock", () => {
    const stage = { w: 680, h: 640 };
    const hero = { w: 440, h: 240 };
    const camera = { x: stage.w / 2, y: stage.h / 2 + 8, s: 0.6 };
    const positions = groupPositions([{ id: "new", kind: "note" }], stage, hero, camera);

    expect(positions.new).toBeDefined();
    const centerY = positions.new.y * camera.s + camera.y;
    const bottom = centerY + cardSize("note").h * camera.s / 2;
    expect(bottom).toBeLessThanOrEqual(stage.h - 84);
  });

  it("clamps a dragged card's bottom end above the floating dock", () => {
    const stage = { w: 1050, h: 840 };
    const camera = { x: stage.w / 2, y: stage.h / 2 + 8, s: 0.92 };
    const size = { w: 232, h: 260 };
    const clamped = clampToStage({ x: 0, y: 1000 }, size, stage, camera);

    const centerY = clamped.y * camera.s + camera.y;
    expect(centerY + size.h * camera.s / 2).toBeLessThanOrEqual(stage.h - CANVAS_DOCK_CLEARANCE + 0.001);
  });

  it("clamps dragged cards inside the side and top margins", () => {
    const stage = { w: 1050, h: 840 };
    const camera = { x: stage.w / 2, y: stage.h / 2 + 8, s: 0.92 };
    const size = { w: 232, h: 260 };
    const clamped = clampToStage({ x: -4000, y: -4000 }, size, stage, camera);

    const centerX = clamped.x * camera.s + camera.x;
    const centerY = clamped.y * camera.s + camera.y;
    expect(centerX - size.w * camera.s / 2).toBeGreaterThanOrEqual(24 - 0.001);
    expect(centerY - size.h * camera.s / 2).toBeGreaterThanOrEqual(62 - 0.001);
  });

  it("leaves in-bounds world positions untouched", () => {
    const stage = { w: 1050, h: 840 };
    const camera = { x: stage.w / 2, y: stage.h / 2 + 8, s: 0.92 };
    const size = { w: 232, h: 260 };
    const pos = { x: 0, y: 0 };
    const clamped = clampToStage(pos, size, stage, camera);

    expect(clamped.x).toBeCloseTo(pos.x, 6);
    expect(clamped.y).toBeCloseTo(pos.y, 6);
  });

  it("does not clamp an axis the card cannot fit", () => {
    const stage = { w: 200, h: 220 };
    const camera = { x: stage.w / 2, y: stage.h / 2 + 8, s: 1 };
    const size = { w: 232, h: 260 };
    const pos = { x: 30, y: 40 };
    const clamped = clampToStage(pos, size, stage, camera);

    expect(clamped.x).toBeCloseTo(pos.x, 6);
    expect(clamped.y).toBeCloseTo(pos.y, 6);
  });
});
