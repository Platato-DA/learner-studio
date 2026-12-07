// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import type { TaskBoard } from "../../../lib/task-board-api";

export const emptyTaskBoard: TaskBoard = {
  cards: [],
  canvas_positions: {},
  session_links: [],
  colors: { todo: "#2563eb", doing: "#a16207", done: "#15803d" },
  revision: 0,
};
