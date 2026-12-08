import assert from "node:assert/strict";
import test from "node:test";
import fc from "fast-check";

import { HERO, cardSize, groupPositions, homeCamera, scatterLayout } from "../features/learner-studio/canvas/scatter-layout";

const mk = (id: string, createdAt: string, pos?: { x: number; y: number; r: number }) =>
  ({ id, createdAt, kind: "idea", pos });

test("scatterLayout keeps cards out of the hero box", () => {
  const items = Array.from({ length: 20 }, (_, i) =>
    mk(`i${i}`, `2026-11-${String(16 - i).padStart(2, "0")}T00:00:00Z`));
  const layout = scatterLayout(items);
  for (const p of Object.values(layout)) {
    const s = cardSize("idea");
    const overlapX = (s.w + HERO.w) / 2 + 20 - Math.abs(p.x);
    const overlapY = (s.h + HERO.h) / 2 + 20 - Math.abs(p.y);
    assert.ok(overlapX <= 0 || overlapY <= 0);
  }
});

test("scatterLayout keeps manually positioned items fixed", () => {
  const pinned = mk("pinned", "2026-11-16T00:00:00Z", { x: 500, y: 300, r: 0 });
  const layout = scatterLayout([pinned, mk("a", "2026-11-15T00:00:00Z")]);
  assert.deepEqual(
    { x: layout.pinned.x, y: layout.pinned.y, r: layout.pinned.r },
    { x: 500, y: 300, r: 0 },
  );
});

test("the home camera leaves the measured hero clear across card heights, angles, and parallax depths", () => {
  fc.assert(fc.property(
    fc.record({ w: fc.integer({ min: 780, max: 1400 }), h: fc.integer({ min: 520, max: 940 }),
      heroW: fc.integer({ min: 380, max: 460 }), heroH: fc.integer({ min: 190, max: 385 }) }),
    fc.array(fc.record({ kind: fc.constantFrom("note", "quote", "sample"), height: fc.integer({ min: 90, max: 285 }) }),
      { minLength: 2, maxLength: 24 }),
    (viewport, shapes) => {
      const items = shapes.map((shape, index) => ({
        ...shape, id: shape.kind + "-" + index, createdAt: new Date(Date.UTC(2026, 0, index + 1)).toISOString(),
      }));
      const home = homeCamera(viewport);
      const layout = scatterLayout(items, viewport);
      for (const item of items) {
        const pos = layout[item.id];
        const width = cardSize(item.kind).w;
        const radians = Math.abs(pos.r) * Math.PI / 180;
        const screenWidth = (width * Math.cos(radians) + item.height * Math.sin(radians)) * home.s;
        const screenHeight = (item.height * Math.cos(radians) + width * Math.sin(radians)) * home.s;
        const x = home.x * (1 + pos.d) + pos.x * home.s;
        const y = home.y * (1 + pos.d) + pos.y * home.s;
        assert.ok(Math.abs(x - viewport.w / 2) >= (viewport.heroW + screenWidth) / 2 ||
          Math.abs(y - viewport.h / 2) >= (viewport.heroH + screenHeight) / 2, item.id);
      }
    },
  ), { seed: 209, numRuns: 100 });
});

test("scatterLayout is deterministic for the same input", () => {
  const items = [
    mk("a", "2026-11-16T00:00:00Z"),
    mk("b", "2026-11-15T00:00:00Z"),
    mk("c", "2026-11-14T00:00:00Z"),
  ];
  assert.deepEqual(scatterLayout(items), scatterLayout(items));
});

test("groups as many related cards as fit without covering the capture or dock", () => {
  const cards = Array.from({ length: 7 }, (_, index) => ({ id: String(index), kind: "quote" }));
  for (const stage of [{ w: 1050, h: 840 }, { w: 680, h: 640 }]) {
    const hero = { w: 440, h: 240 };
    const camera = { x: stage.w / 2, y: stage.h / 2 + 8, s: stage.w > 760 ? .92 : .6 };
    const positions = groupPositions(cards, stage, hero, camera);
    assert.ok(positions["0"], "the newly saved card gets the first slot");
    const { w, h } = cardSize("quote");
    const boxes = Object.values(positions).map(point => ({
      x: point.x * camera.s + camera.x,
      y: point.y * camera.s + camera.y,
    }));
    for (const [index, point] of boxes.entries()) {
      assert.ok(point.x - w * camera.s / 2 >= 24);
      assert.ok(point.x + w * camera.s / 2 <= stage.w - 24);
      assert.ok(point.y - h * camera.s / 2 >= 62);
      assert.ok(point.y + h * camera.s / 2 <= stage.h - 78);
      assert.ok(Math.abs(point.x - stage.w / 2) >= (hero.w + w * camera.s) / 2
        || Math.abs(point.y - stage.h / 2) >= (hero.h + h * camera.s) / 2);
      for (const other of boxes.slice(index + 1)) {
        assert.ok(Math.abs(other.x - point.x) >= w * camera.s || Math.abs(other.y - point.y) >= h * camera.s);
      }
    }
  }
});
