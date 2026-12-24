import { Link } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { Icon } from "../../design/Icon";
import { ButtonLink, Dialog, DueTag } from "../../design/ui";
import { texts } from "../../texts";
import type { Dossier } from "../../types/api";
import { formatDay } from "../../utils/format";
import { dossierPath } from "../home/taskView";
import { chartStages } from "./stages";

const t = texts.registry;

/** Where the file stands and what comes next, without leaving the list. */
export function DossierSheet({ dossier, onClose }: { dossier: Dossier; onClose: () => void }) {
  const { user_id, permissions } = useAuth();
  const reached = chartStages.indexOf(dossier.stage);
  const finished = dossier.stage === "awarded";
  const interview = !dossier.saved_as_tender && dossier.session_id;
  const canBuy = permissions.includes("assistant.use");
  // Nobody decides on their own request.
  const decides =
    dossier.next_role === "validator" && permissions.includes("validation.decide") && dossier.owner_user_id !== user_id;
  const open = interview ? (dossier.owner_user_id === user_id ? t.resume : t.readInterview) : t.open;
  return (
    <Dialog side title={dossier.title ?? t.untitled} onClose={onClose}>
      <p className="quiet">{t.followedBy(dossier.tender_reference, dossier.owner_name ?? t.unknownOwner)}</p>
      <div>
        <DueTag {...dossier} />
        {dossier.due_at ? (
          <p className="quiet">
            {t.dueOn(formatDay(dossier.due_at))} {texts.due.hint}
          </p>
        ) : null}
      </div>
      {dossier.needs_check ? (
        <p className="notice wrong">
          <Icon name="alert" />
          {t.checkDetail}
        </p>
      ) : null}
      {reached < 0 ? (
        <p>
          <strong>{texts.stages[dossier.stage]}</strong>
        </p>
      ) : (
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
      )}
      <p className="next">
        {t.columns[4]}
        <strong>{(dossier.next_step && texts.steps[dossier.next_step]) || t.noAction}</strong>
      </p>
      <div className="actions">
        {decides ? <ButtonLink to="/approvals">{t.giveDecision}</ButtonLink> : null}
        {interview && !canBuy ? (
          <p className="quiet">{t.notYet}</p>
        ) : decides ? (
          <Link to={dossierPath(dossier)}>{open}</Link>
        ) : (
          <ButtonLink to={dossierPath(dossier)}>{open}</ButtonLink>
        )}
        <button type="button" className="link" onClick={onClose}>
          {texts.common.close}
        </button>
      </div>
    </Dialog>
  );
}
