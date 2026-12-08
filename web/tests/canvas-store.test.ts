import assert from "node:assert/strict";
import test from "node:test";

import { mergeItems, releasedDrags } from "../features/learner-studio/canvas/canvas-store";
import { relatedCards } from "../features/learner-studio/canvas/related-cards";

const task = (id: string, kind = "understand") => ({
  id, title: `t-${id}`, note: "", status: "todo" as const, archived: false,
  created_at: "2026-11-16T00:00:00Z", updated_at: "2026-11-16T00:00:00Z",
  workspace_id: "", kind: kind as never,
});

test("mergeItems maps idea/task/doubt/review and filters archived + other-workspace tasks", () => {
  const items = mergeItems(
    {
      cards: [task("a", "idea"), task("b"), { ...task("c"), archived: true },
              { ...task("d"), workspace_id: "other" }],
      canvas_positions: { "doubt:x": { x: 1, y: 2, r: 0 } },
      colors: {} as never, session_links: [], revision: 1,
    },
    [{ id: "x", text: "why?", course_id: "c1", resolved: false,
       created_at: 1731628800000, matches: [] } as never],
    { due: 3 } as never,
    "",
  );
  const refs = items.map((i) => i.ref).sort();
  assert.deepEqual(refs, ["doubt:x", "review:due", "task:a", "task:b"]);
  assert.deepEqual(items.find((i) => i.ref === "doubt:x")!.pos, { x: 1, y: 2, r: 0 });
  assert.equal(items.find((i) => i.ref === "review:due")!.entity, "review");
});

test("task coordinates use the same workspace revision guard as other canvas objects", () => {
  const legacy = { x: 12, y: 24, r: 0 };
  const moved = { x: 24, y: 48, r: 0 };
  const cards = [{ ...task("a", "idea"), workspace_id: "school", pos: legacy }];
  const [oldCard] = mergeItems({ cards }, [], { due: 0 }, "school");
  assert.deepEqual(oldCard.pos, legacy);
  assert.equal(oldCard.savedCanvasPos, null);
  const [canvasCard] = mergeItems({
    cards: [{ ...cards[0], kind: "exam" }],
    canvas_positions: { "workspace:school:task:a": moved },
  }, [], { due: 0 }, "school");
  assert.equal(canvasCard.ref, oldCard.ref);
  assert.deepEqual(canvasCard.pos, moved);
  assert.deepEqual(canvasCard.savedCanvasPos, moved);
});

test("mergeItems omits the review card when nothing is due", () => {
  const items = mergeItems(
    { cards: [task("a", "idea")], canvas_positions: {}, colors: {} as never,
      session_links: [], revision: 1 },
    [], { due: 0 } as never, "",
  );
  assert.equal(items.some((i) => i.entity === "review"), false);
});

test("mergeItems ignores canvas_positions for unknown refs", () => {
  const items = mergeItems(
    { cards: [], canvas_positions: { "doubt:gone": { x: 0, y: 0, r: 0 } },
      colors: {} as never, session_links: [], revision: 1 },
    [], { due: 0 } as never, "",
  );
  assert.deepEqual(items, []);
});

test("related cards match local titles without writing saved coordinates", () => {
  const board = {
    cards: [
      { ...task("a"), title: "条件概率", pos: { x: 20, y: 40, r: 0 } },
      { ...task("b"), title: "Conditional EVENT" },
      { ...task("elsewhere"), title: "条件概率", workspace_id: "other" },
    ],
  };
  const items = mergeItems(board, [], { due: 0 }, "");
  const before = JSON.stringify(items);
  assert.deepEqual(relatedCards("条件概率 and an event", items), ["task:a", "task:b"]);
  assert.equal(JSON.stringify(items), before);
});

test("shared review IDs use workspace-local coordinates and still read the original default", () => {
  const legacy = { x: 1, y: 2, r: 0 };
  const school = { x: 14, y: 29, r: 0 };
  const board = { cards: [], canvas_positions: { "review:due": legacy, "workspace:school:review:due": school } };
  assert.deepEqual(mergeItems(board, [], { due: 1 }, "")[0].pos, legacy);
  assert.deepEqual(mergeItems(board, [], { due: 1 }, "school")[0].pos, school);
  assert.equal(mergeItems(board, [], { due: 1 }, "next")[0].pos, null);
  assert.match(mergeItems(board, [], { due: 1 }, "school")[0].href ?? "", /source=native/);
  assert.match(mergeItems(board, [], { due: 0 }, "school", [], 1)[0].href ?? "", /view=library&status=due/);
});

test("mergeItems maps sample spaces to draggable canvas items with saved positions", () => {
  const items = mergeItems(
    { cards: [], canvas_positions: { "sample:probability": { x: 9, y: 8, r: 2 } },
      colors: {} as never, session_links: [], revision: 1 },
    [], { due: 0 } as never, "",
    [{ key: "probability", subject_family: "stem", course_id: null,
       title: { zh: "概率论", en: "Probability" },
       description: { zh: "原创讲义", en: "Original worked examples" } } as never],
  );
  assert.equal(items.length, 1);
  const sample = items[0];
  assert.equal(sample.ref, "sample:probability");
  assert.equal(sample.entity, "sample");
  assert.deepEqual(sample.pos, { x: 9, y: 8, r: 2 });
  assert.equal(sample.createdAt, "9999-01-01T00:00:00.000Z");
});

test("releasedDrags keeps in-flight drops and frees only published positions", () => {
  const item = (ref: string, pos: { x: number; y: number; r: number } | null) =>
    ({ ref, entity: "doubt", title: "q", pos, createdAt: "", payload: {} }) as never;
  const drags = { a: { x: 50.6, y: 30.2, r: 1 } };
  // Board has not published anything for `a` yet: the drop must be kept.
  assert.deepEqual(releasedDrags(drags, [item("a", null)], new Set(["a"])), []);
  // A stale published position must not beat an in-flight drop either.
  assert.deepEqual(
    releasedDrags(drags, [item("a", { x: 10, y: 10, r: 1 })], new Set(["a"])),
    [],
  );
  // Once the board echoes the drop (rounded like the persisted payload) or the
  // move settled, the transient is released to the authoritative position.
  assert.deepEqual(
    releasedDrags(drags, [item("a", { x: 51, y: 30, r: 1 })], new Set(["a"])),
    ["a"],
  );
  assert.deepEqual(
    releasedDrags(drags, [item("a", { x: 10, y: 10, r: 1 })], new Set()),
    ["a"],
  );
});

test("review card uses a stable createdAt so board revisions don't re-scatter", () => {
  const merge = () => mergeItems(
    { cards: [], canvas_positions: {}, colors: {} as never,
      session_links: [], revision: 1 },
    [], { due: 1 } as never, "",
  );
  assert.equal(merge()[0].createdAt, merge()[0].createdAt);
});
