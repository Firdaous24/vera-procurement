import type { Stage } from "../../types/api";

/** The five stages of a tender, in order. A cancelled one is outside of them. */
export const chartStages: Stage[] = ["drafting", "offers_expected", "evaluation", "validation", "awarded"];
