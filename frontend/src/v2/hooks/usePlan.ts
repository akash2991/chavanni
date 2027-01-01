import { useMemo } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { keptAnswer } from "../lib/answers";
import { readPlan, readPlanMasked } from "../lib/planning";
import { useLoaded } from "./useLoaded";

type PlanNote = components["schemas"]["PlanningResponse"];

const PLAN_URL = "/api/planning";
/** The file is the same on every page, so its last answer is kept under one token until something is saved. */
const KEPT = {};
const FRESH_FOR = 10 * 60 * 1000;
let askedAt = 0;

const ask = (url: string, init: RequestInit) => {
  askedAt = Date.now();
  return apiJson<PlanNote>(url, init);
};
/** For the parts other pages show: the file isn't read again on every change of page. */
const askRarely = (url: string, init: RequestInit) => {
  const kept = keptAnswer<PlanNote>(KEPT, url);
  return kept && Date.now() - askedAt < FRESH_FOR ? Promise.resolve(kept) : ask(url, init);
};

/**
 * `PLANNING.md` as read, with amounts hidden in privacy mode, and today's date in India. The planning page asks for
 * the file each time it opens (`fresh`); the other pages start from the last answer, at once.
 */
export function usePlan(privacy: boolean, fresh = false) {
  const { data, failed, retry } = useLoaded<PlanNote>(PLAN_URL, KEPT, fresh ? ask : askRarely);
  const text = data?.text ?? null;
  const plan = useMemo(() => (text === null ? null : (privacy ? readPlanMasked : readPlan)(text)), [text, privacy]);
  return { loaded: data !== null, plan, today: data?.today ?? null, failed, retry };
}
