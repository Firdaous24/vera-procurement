import { Icon } from "../../design/Icon";
import { texts } from "../../texts";
import type { Dossier } from "../../types/api";
import { chartStages } from "./stages";

const t = texts.registry;

/** The five stages of a dossier, with the one it has reached. */
export function StagePath({ dossier }: { dossier: Pick<Dossier, "stage" | "offer_count"> }) {
  const reached = chartStages.indexOf(dossier.stage);
  const finished = dossier.stage === "awarded";
  if (reached < 0) {
    return (
      <p>
        <strong>{texts.stages[dossier.stage]}</strong>
      </p>
    );
  }
  return (
    <ol className="path" aria-label={t.path}>
      {chartStages.map((stage, index) => {
        const done = index < reached || finished;
        const here = index === reached && !finished;
        return (
          <li key={stage} className={done ? "done" : here ? "here" : undefined} aria-current={here ? "step" : undefined}>
            <span className="number" aria-hidden="true">
              {done ? <Icon name="check" size={18} /> : index + 1}
            </span>
            {texts.stages[stage]}
            {stage === "offers_expected" && dossier.offer_count ? <span>{t.offers(dossier.offer_count)}</span> : null}
          </li>
        );
      })}
    </ol>
  );
}
