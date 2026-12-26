export type Topic = "video_editing" | "motion_graphics" | "viral_script" | "blender_3d" | "full_stack_product" | "marketing_persuasion";
export type Ask = (request: { system: string; prompt: string; images: string[]; role: "maker" | "eyes" | "critic" }) => Promise<string>;

export interface Options {
  critic?: Ask;
  eyes?: Ask;
  render?: (draft: string, blueprint: Record<string, unknown>) => Promise<string> | string;
  maxRedos?: number;
  passScore?: number;
  memory?: boolean | string;
  onEvent?: (name: string, details: Record<string, unknown>) => void;
}

export interface Result {
  text: string;
  passed: boolean;
  usedStudio: boolean;
  path: string | null;
  problems: string[];
  redos: number;
  score: number | null;
  scores: Record<string, number>;
  assumptions: string[];
  blueprint: Record<string, unknown> | null;
  parts: Record<string, Omit<Result, "usedStudio">>;
}

export class StudioError extends Error {}

export class Studio {
  constructor(ask: Ask, options?: Options);
  static claude(options?: Options & { model?: string; criticModel?: string; apiKey?: string }): Studio;
  static openai(options: Options & { model: string; criticModel?: string; apiKey?: string; baseUrl?: string }): Studio;
  static local(options: Options & { model: string; criticModel?: string; baseUrl?: string }): Studio;
  run(message: string, options?: { media?: string[]; topics?: Topic[] | null }): Promise<Result>;
}
