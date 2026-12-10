import { describe, expect, it } from "vitest";

import { cardSize, groupPositions } from "../features/learner-studio/canvas/scatter-layout";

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
});
