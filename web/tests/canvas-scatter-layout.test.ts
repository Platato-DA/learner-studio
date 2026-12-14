import assert from "node:assert/strict";
import test from "node:test";
import fc from "fast-check";

import { CANVAS_DOCK_CLEARANCE, HERO, cardSize, groupPositions, homeCamera, maximumVisibleScale, parallaxOffset, scatterLayout, stableScatterLayout } from "../features/learner-studio/canvas/scatter-layout";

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

test("zoomed screen rectangles clear the hero, dock and each other including overflow", () => {
  fc.assert(fc.property(
    fc.record({
      w: fc.integer({ min: 760, max: 1550 }), h: fc.integer({ min: 580, max: 990 }),
      dockClearance: fc.integer({ min: 84, max: 150 }), zoom: fc.integer({ min: 30, max: 220 }),
      dx: fc.integer({ min: -400, max: 400 }), dy: fc.integer({ min: -250, max: 250 }),
    }),
    fc.array(fc.record({ kind: fc.constantFrom("note", "sample", "quote"), height: fc.integer({ min: 90, max: 260 }) }),
      { minLength: 4, maxLength: 28 }),
    ({ w, h, dockClearance, zoom, dx, dy }, shapes) => {
      const camera = { x: w / 2 + dx, y: h / 2 + dy, s: zoom / 100 };
      const viewport = { w, h, dockClearance, heroW: 440, heroH: 348, camera };
      const depth = parallaxOffset(camera, homeCamera(viewport));
      const items = shapes.map((shape, index) => ({
        ...shape, id: "card-" + index, createdAt: new Date(1000 * index).toISOString(),
      }));
      const occupied = [{ x: w / 2, y: h / 2, width: viewport.heroW, height: viewport.heroH }];
      const cap = maximumVisibleScale(items, viewport);
      const atLimit = stableScatterLayout(items, {}, { ...viewport, camera: { ...camera, s: cap } });
      assert.ok(Object.values(atLimit).some(position => !position.overflow), "the zoom limit leaves a complete card visible");
      const initial = stableScatterLayout(items.slice(0, -1), {}, viewport);
      const layout = stableScatterLayout([...items].reverse(), initial, viewport);
      for (const item of items) {
        const pos = layout[item.id];
        if (initial[item.id]) assert.deepEqual(pos, initial[item.id]);
        const radians = Math.abs(pos.r) * Math.PI / 180;
        const card = cardSize(item.kind);
        const width = (card.w * Math.cos(radians) + item.height * Math.sin(radians)) * camera.s;
        const height = (item.height * Math.cos(radians) + card.w * Math.sin(radians)) * camera.s;
        const x = camera.x + (pos.x + depth.x * pos.d) * camera.s;
        const y = camera.y + (pos.y + depth.y * pos.d) * camera.s;
        if (pos.overflow) {
          assert.ok(x - width / 2 > w);
        } else {
          assert.ok(x - width / 2 >= 24 && x + width / 2 <= w - 24);
          assert.ok(y - height / 2 >= 62 && y + height / 2 <= h - dockClearance);
        }
        for (const other of occupied) {
          assert.ok(Math.abs(x - other.x) >= (width + other.width) / 2 ||
            Math.abs(y - other.y) >= (height + other.height) / 2);
        }
        occupied.push({ x, y, width, height });
      }
    },
  ), { seed: 225, numRuns: 180 });
});

test("scatterLayout is deterministic for the same input", () => {
  const items = [
    mk("a", "2026-11-16T00:00:00Z"),
    mk("b", "2026-11-15T00:00:00Z"),
    mk("c", "2026-11-14T00:00:00Z"),
  ];
  assert.deepEqual(scatterLayout(items), scatterLayout(items));
});

test("stableScatterLayout keeps every existing coordinate when a new unpositioned card arrives", () => {
  const viewport = { w: 1050, h: 840, heroW: 440, heroH: 240 };
  const first = [
    mk("a", "2026-11-16T00:00:00Z"),
    mk("b", "2026-11-15T00:00:00Z"),
    mk("c", "2026-11-14T00:00:00Z"),
  ];
  const assigned = stableScatterLayout(first, {}, viewport);
  const grown = stableScatterLayout([mk("new", "2026-11-17T00:00:00Z"), ...first], assigned, viewport);
  for (const item of first) {
    assert.deepEqual(grown[item.id], assigned[item.id], `${item.id} must not move`);
  }
  assert.ok(grown.new, "the new card still receives a position");
});

test("stableScatterLayout is a fixed point once positions are assigned", () => {
  const viewport = { w: 1050, h: 840, heroW: 440, heroH: 240 };
  const items = [
    mk("a", "2026-11-16T00:00:00Z"),
    mk("b", "2026-11-15T00:00:00Z"),
    mk("c", "2026-11-14T00:00:00Z"),
    mk("d", "2026-11-13T00:00:00Z"),
  ];
  const assigned = stableScatterLayout(items, {}, viewport);
  assert.deepEqual(stableScatterLayout(items, assigned, viewport), assigned);
});

test("stableScatterLayout leaves manually positioned cards to their saved pos", () => {
  const viewport = { w: 1050, h: 840, heroW: 440, heroH: 240 };
  const pinned = mk("pinned", "2026-11-16T00:00:00Z", { x: 500, y: 300, r: 0 });
  const assigned = stableScatterLayout([pinned], {}, viewport);
  const grown = stableScatterLayout([mk("new", "2026-11-17T00:00:00Z"), pinned], assigned, viewport);
  assert.deepEqual(
    { x: grown.pinned.x, y: grown.pinned.y, r: grown.pinned.r },
    { x: 500, y: 300, r: 0 },
  );
});

test("scatter placement keeps card bottoms above the dock when the viewport is known", () => {
  const viewport = { w: 1050, h: 840, heroW: 440, heroH: 240 };
  const items = [
    mk("a", "2026-11-16T00:00:00Z"),
    mk("b", "2026-11-15T00:00:00Z"),
    mk("c", "2026-11-14T00:00:00Z"),
  ];
  const home = homeCamera(viewport);
  const layout = scatterLayout(items, viewport);
  for (const item of items) {
    const pos = layout[item.id];
    const visibleY = pos.y + home.y / home.s * (pos.d ?? 0);
    const bottom = visibleY * home.s + home.y + cardSize(item.kind).h * home.s / 2;
    assert.ok(bottom <= viewport.h - CANVAS_DOCK_CLEARANCE + 1, `${item.id} bottom ${bottom}`);
  }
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
      assert.ok(point.y + h * camera.s / 2 <= stage.h - 84);
      assert.ok(Math.abs(point.x - stage.w / 2) >= (hero.w + w * camera.s) / 2
        || Math.abs(point.y - stage.h / 2) >= (hero.h + h * camera.s) / 2);
      for (const other of boxes.slice(index + 1)) {
        assert.ok(Math.abs(other.x - point.x) >= w * camera.s || Math.abs(other.y - point.y) >= h * camera.s);
      }
    }
  }
});

test("successive default notes have separate rotated screen rectangles after the home transform", () => {
  const stage = { w: 1280, h: 800, heroW: 440, heroH: 220 };
  const home = homeCamera(stage);
  const items: ReturnType<typeof mk>[] = [];
  let layout: ReturnType<typeof stableScatterLayout> = {};
  for (let index = 0; index < 12; index++) {
    items.unshift(mk("note-" + index, new Date(Date.UTC(2026, 0, index + 1)).toISOString()));
    const next = stableScatterLayout(items, layout, stage);
    for (const id of Object.keys(layout)) assert.deepEqual(next[id], layout[id]);
    const occupied = [{ x: stage.w / 2, y: stage.h / 2, w: stage.heroW, h: stage.heroH }];
    for (const position of Object.values(next)) {
      const angle = Math.abs(position.r) * Math.PI / 180;
      const card = cardSize("note");
      const w = (card.w * Math.cos(angle) + card.h * Math.sin(angle)) * home.s;
      const h = (card.h * Math.cos(angle) + card.w * Math.sin(angle)) * home.s;
      const x = home.x * (1 + position.d) + position.x * home.s;
      const y = home.y * (1 + position.d) + position.y * home.s;
      assert.ok(x - w / 2 >= 24 && x + w / 2 <= stage.w - 24);
      assert.ok(y - h / 2 >= 62 && y + h / 2 <= stage.h - CANVAS_DOCK_CLEARANCE);
      for (const other of occupied) {
        assert.ok(Math.abs(x - other.x) >= (w + other.w) / 2 || Math.abs(y - other.y) >= (h + other.h) / 2);
      }
      occupied.push({ x, y, w, h });
    }
    layout = next;
  }
});
