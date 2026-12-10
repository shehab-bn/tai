import type { AgentEvent, TurnStep, WebSources } from "./api";

export type Step = { tool: string; detail: string; result?: string; error?: boolean; asked?: string };
type Group = { kind: "analysis"; attachmentIds: string[] } | { kind: "image"; attachmentIds: string[] } | { kind: "model"; profile: string } | { kind: "user"; text: string; attachmentIds?: string[] } | { kind: "bot"; steps: Step[]; trail?: TurnStep[]; texts: string[]; answerIndices?: Record<number, number>; displayModel?: string; webSources?: WebSources[]; webDerived?: boolean; checkOutput?: string; checkNotice?: string; error?: string; resumed?: boolean };

// Fold the raw event stream into turns: user message, then one bot block
// holding its tool steps (collapsed) and its text replies.
export function groupEvents(events: AgentEvent[], includeAnswerIndices = false): Group[] {
  const out: Group[] = [];
  let partial = "";
  let webDerived = false;
  let bot: Extract<Group, { kind: "bot" }> | null = null;
  const ensure = () => {
    if (!bot) {
      bot = { kind: "bot", steps: [], texts: [] };
      if (webDerived) bot.webDerived = true;
      out.push(bot);
    }
    return bot;
  };
  for (const [index, ev] of events.entries()) {
    if (ev.type === "web_sources" || ((ev.type === "assistant" || ev.type === "assistant_delta") && ev.web_derived)) {
      webDerived = true;
      ensure().webDerived = true;
    }
    if (ev.type === "model_switched") {
      out.push({ kind: "model", profile: ev.profile });
    } else if (ev.type === "user") {
      out.push({ kind: "user", text: ev.text, ...(ev.attachment_ids && { attachmentIds: ev.attachment_ids }) });
      if (partial) ensure().texts.push(partial);
      partial = "";
      bot = null;
    } else if (ev.type === "analysis_completed") {
      out.push({ kind: "analysis", attachmentIds: ev.attachment_ids });
      bot = null;
    } else if (ev.type === "image_generated") {
      out.push({ kind: "image", attachmentIds: ev.attachment_ids });
    } else if (ev.type === "web_sources") {
      const turn = ensure();
      (turn.webSources ??= []).push(ev);
    } else if (ev.type === "turn_step") {
      const answer = ensure();
      const trail = (answer.trail ??= []);
      const prior = trail.findIndex((step) => step.step === ev.step);
      if (prior < 0) trail.push(ev);
      else trail[prior] = ev;
    } else if (ev.type === "tool_call") {
      const a = ev.args;
      ensure().steps.push({ tool: ev.tool.replace(/^(infra|browser|media)_/, ""), detail: String(a.command ?? a.url ?? a.server ?? "") });
    } else if (ev.type === "tool_result") {
      const b = ensure();
      const last = [...b.steps].reverse().find((s) => s.result === undefined);
      if (last) Object.assign(last, { result: ev.preview, error: ev.error });
    } else if (ev.type === "approval_needed") {
      ensure().steps.push({ tool: ev.tool.replace(/^(infra|browser|media)_/, ""), detail: String(ev.args.command ?? ""), asked: ev.risk });
    } else if (ev.type === "project_check_notice" || ev.type === "attachment_notice" || ev.type === "brain_notice" || ev.type === "skill_notice") {
      const turn = ensure();
      turn.checkNotice = turn.checkNotice ? `${turn.checkNotice} ${ev.text}` : ev.text;
    } else if (ev.type === "project_check_output") {
      const turn = ensure();
      turn.checkOutput = (turn.checkOutput ?? "") + ev.text;
    } else if (ev.type === "assistant_delta") {
      partial += ev.text;
    } else if (ev.type === "assistant_resumed") {
      ensure().resumed = true;
    } else if (ev.type === "assistant") {
      partial = "";
      const answer = ensure();
      if (ev.display_model) answer.displayModel = ev.model;
      if (includeAnswerIndices) (answer.answerIndices ??= {})[answer.texts.length] = index;
      answer.texts.push(ev.text);
    } else if (ev.type === "error") {
      ensure().error = ev.text;
    }
  }
  if (partial) ensure().texts.push(partial);
  return out;
}
