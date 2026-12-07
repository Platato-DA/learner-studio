// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
export const RESOURCE_KINDS = [
  "attachments",
  "books",
  "reading",
  "notebooks",
  "chat_history",
  "my_agents",
  "question_bank",
  "memory",
  "knowledge",
  "persona",
  "agent",
  "partner",
  "partner_group",
  "skills",
  "mcp",
] as const;
export type ResourceKind = (typeof RESOURCE_KINDS)[number];
export type ResourceReuse = Record<ResourceKind, boolean>;
export const DEFAULT_RESOURCE_REUSE: ResourceReuse = {
  attachments: false,
  books: false,
  reading: false,
  notebooks: false,
  chat_history: false,
  my_agents: false,
  question_bank: false,
  memory: false,
  knowledge: true,
  persona: true,
  agent: true,
  partner: true,
  partner_group: true,
  skills: true,
  mcp: true,
};
export function retainedKnowledgeBases(
  names: string[],
  agents: Set<string>,
  reuse: ResourceReuse,
) {
  return names.filter(
    (name) => reuse[agents.has(name) ? "agent" : "knowledge"],
  );
}

/** Consume only the selections included in the admitted turn. */
export function unsubmittedSelections<Item>(
  current: Item[],
  submitted: Item[],
): Item[] {
  if (!submitted.length) return current;
  const sent = new Set(submitted);
  return current.filter((item) => !sent.has(item));
}
