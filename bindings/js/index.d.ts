export interface SayanoxChatResponse {
  reply: string;
  model: string;
}

export interface SayanoxTeamStep {
  agent: string;
  subtask: string;
  output: string;
  tools_used: string[];
}

export interface SayanoxTeamResponse {
  task: string;
  mode: string;
  steps: SayanoxTeamStep[];
  final_answer: string;
}

export declare class SayanoxAgentClient {
  baseUrl: string;
  constructor(baseUrl?: string);
  health(): Promise<Record<string, unknown>>;
  chat(message: string, model?: string): Promise<SayanoxChatResponse>;
  runTeam(task: string, mode?: "sequential" | "parallel"): Promise<SayanoxTeamResponse>;
  listTools(): Promise<{ tools: Array<Record<string, unknown>> }>;
  executeTool(name: string, argumentsObj?: Record<string, unknown>): Promise<{ name: string; output: string }>;
  listFacts(limit?: number): Promise<{ facts: Array<Record<string, unknown>>; summary: Record<string, unknown> | null }>;
  addFact(fact: string, category?: string): Promise<{ ok: boolean; id: number | null }>;
  summarizeMemory(prune?: boolean): Promise<{ summary: string }>;
  clearMemory(): Promise<{ ok: boolean }>;
}
