/**
 * 九项满分合计 130。综合分 = round(100 * 九项之和 / 130)。
 * 撮合漏斗曾经把九项写成中位分，这里按综合分拆开，再按差距挪分。
 * 与 backend allocate_dimension_scores 同一套整数规则。
 */

export const SCORE_DIM_MAX: { key: string; max: number }[] = [
  { key: "background_match", max: 10 },
  { key: "skills_overlap", max: 30 },
  { key: "experience_relevance", max: 30 },
  { key: "seniority", max: 10 },
  { key: "language_requirement", max: 10 },
  { key: "company_score", max: 10 },
  { key: "salary_match", max: 10 },
  { key: "location_match", max: 10 },
  { key: "culture_workload_match", max: 10 },
];

const DIM_SUM = SCORE_DIM_MAX.reduce((sum, dim) => sum + dim.max, 0);

const EXP_GAP_RE = /经验|实施|项目|经历|年限|部署/;
const DOMAIN_RE = /政务|行业|领域|专业背景/;
const COMM_POS_RE = /沟通|文档|表达|写作|语言/;
const COMM_OK_RE = /尚可|较强|良好|熟练|不错|匹配|较好/;
const COMM_BAD_RE = /沟通不足|表达不足|文档能力不足|语言不足|缺沟通/;
const COMM_STRONG_RE = /尚可|较强|良好|较好/;

export interface GapSignal {
  skill?: string;
  gap?: string;
  current_level?: string;
  priority?: string;
}

function placeholderDimensions(): Record<string, number> {
  return Object.fromEntries(SCORE_DIM_MAX.map(({ key, max }) => [key, Math.floor(max / 2)]));
}

export function dimensionsArePlaceholder(scores: Record<string, number> | undefined): boolean {
  if (!scores) return false;
  const neutral = placeholderDimensions();
  return Object.entries(neutral).every(([key, mid]) => Number(scores[key]) === mid);
}

function overallPointTarget(overall: number): number {
  const clamped = Math.max(0, Math.min(100, overall));
  return Math.floor((clamped * DIM_SUM + 50) / 100);
}

function fitPoints(raw: number[], maxima: number[], target: number): number[] {
  const n = raw.length;
  if (target <= 0 || n === 0) return raw.map(() => 0);
  const total = raw.reduce((sum, value) => sum + value, 0);
  const scaled = total > 0
    ? raw.map((value) => (value * target) / total)
    : maxima.map((max) => (target * max) / DIM_SUM);
  const floors = scaled.map((value, i) => Math.min(maxima[i], Math.floor(value)));
  let leftover = target - floors.reduce((sum, value) => sum + value, 0);
  const order = scaled
    .map((value, i) => ({ i, frac: value - floors[i], max: maxima[i] }))
    .sort((a, b) => b.frac - a.frac || b.max - a.max)
    .map((item) => item.i);
  let guard = 0;
  while (leftover > 0 && guard < 400) {
    guard += 1;
    let moved = false;
    for (const i of order) {
      if (floors[i] < maxima[i]) {
        floors[i] += 1;
        leftover -= 1;
        moved = true;
        if (leftover === 0) break;
      }
    }
    if (!moved) break;
  }
  while (leftover < 0 && guard < 800) {
    guard += 1;
    let i = 0;
    for (let j = 1; j < n; j += 1) {
      if (floors[j] > floors[i]) i = j;
    }
    if (floors[i] <= 0) break;
    floors[i] -= 1;
    leftover += 1;
  }
  return floors;
}

function proportionalDimensions(overall: number): Record<string, number> {
  const fitted = fitPoints(
    SCORE_DIM_MAX.map(({ max }) => (overall / 100) * max),
    SCORE_DIM_MAX.map(({ max }) => max),
    overallPointTarget(overall),
  );
  return Object.fromEntries(SCORE_DIM_MAX.map(({ key }, i) => [key, fitted[i]]));
}

export function allocateDimensionScores(
  overall: number,
  options?: {
    gaps?: GapSignal[];
    missing?: string[];
    matched?: string[];
    summary?: string;
    fitNotes?: string;
  },
): Record<string, number> {
  const overallI = Math.max(0, Math.min(100, Math.round(Number(overall) || 0)));
  const dims = proportionalDimensions(overallI);
  if (overallI <= 0) return dims;

  const gaps = (options?.gaps || []).filter((gap) => gap && typeof gap === "object");
  const missing = (options?.missing || []).map((item) => String(item).trim()).filter(Boolean);
  const matched = (options?.matched || []).map((item) => String(item).trim()).filter(Boolean);
  const text = [
    options?.summary || "",
    options?.fitNotes || "",
    missing.join(" "),
    gaps.map((gap) => `${gap.skill || ""} ${gap.gap || ""} ${gap.current_level || ""}`).join(" "),
  ].join(" ");

  let expPts = 0;
  for (const gap of gaps) {
    const blob = `${gap.skill || ""} ${gap.gap || ""} ${gap.current_level || ""}`;
    if (!EXP_GAP_RE.test(blob)) continue;
    const priority = gap.priority || "medium";
    expPts += priority === "high" ? 2 : priority === "medium" ? 1 : 0;
  }
  const skillPts = Math.max(0, missing.length - matched.length);
  const bgPts = DOMAIN_RE.test(text) ? 1 : 0;
  let langRoom = 0;
  if (COMM_POS_RE.test(text) && COMM_OK_RE.test(text) && !COMM_BAD_RE.test(text)) {
    langRoom = COMM_STRONG_RE.test(text) ? 4 : 2;
  }
  langRoom = Math.min(langRoom, 10 - dims.language_requirement);

  const donors: [string, number][] = [
    ["experience_relevance", expPts],
    ["skills_overlap", skillPts],
    ["background_match", bgPts],
  ];
  let budget = Math.min(
    donors.reduce((sum, [, pts]) => sum + pts, 0),
    langRoom,
  );
  for (const [key, pts] of donors) {
    if (budget <= 0 || pts <= 0) continue;
    const floor = Math.max(0, Math.floor(dims[key] / 3));
    const room = Math.max(0, dims[key] - floor);
    const move = Math.min(pts, room, budget);
    dims[key] -= move;
    dims.language_requirement += move;
    budget -= move;
  }
  return dims;
}

export function displayDimensions(
  scores: Record<string, number> | undefined,
  options?: {
    gaps?: GapSignal[];
    missing?: string[];
    matched?: string[];
    summary?: string;
    fitNotes?: string;
    overall?: number;
  },
): Record<string, number> {
  const overall = Number(options?.overall ?? scores?.overall ?? 0);
  if (!dimensionsArePlaceholder(scores)) {
    const out: Record<string, number> = {};
    for (const { key } of SCORE_DIM_MAX) out[key] = Number(scores?.[key] ?? 0);
    return out;
  }
  return allocateDimensionScores(overall, options);
}
