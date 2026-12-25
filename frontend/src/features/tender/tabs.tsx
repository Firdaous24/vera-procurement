import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { Icon } from "../../design/Icon";
import { Blank, Button, ButtonLink, DueTag } from "../../design/ui";
import { criterionName, serverText, serverTexts } from "../../serverTexts";
import { texts } from "../../texts";
import type { GmailSupplierResponseEvaluation } from "../../types/api";
import { formatDay, formatMoment, formatMoney } from "../../utils/format";
import { textBlocks } from "../assistant/document";
import { DocumentBlocks } from "../assistant/document/DocumentBlocks";
import { Downloads, SpecificationSheet } from "../assistant/SpecificationSheet";
import { actionHistory, author } from "../journal/history";
import { Timeline } from "../journal/Timeline";
import { StagePath } from "../registry/StagePath";
import { Remarks } from "./Remarks";
import { ScoringDetail, ScoringProposal, ScoringTable } from "./ScoringViews";
import { comparedOffers, object, proposalOf, text, type TenderData, type TenderDocument } from "./tenderData";

const t = texts.tender;
const a = texts.approvals;

function approval(document: TenderDocument): string | null {
  if (document.kind !== "version" || document.run.status !== "approved") return document.kind === "none" ? null : t.approvalUnknown;
  const { approved_by_name: name, approved_at: at } = document.run;
  return name && at ? t.approvedBy(name, formatDay(at)) : t.approvalUnknown;
}

/** Whether this person may decide now, and where. Nobody decides on their own request. */
function useDecisionPath({ validation, dossier }: TenderData): string | null {
  const { permissions, user_id } = useAuth();
  if (!permissions.includes("validation.decide") || !validation) return null;
  if (dossier?.next_role !== "validator" || validation.request.metadata?.requested_by_user_id === user_id) return null;
  return `/approvals?id=${encodeURIComponent(validation.validation_id)}`;
}

export function OverviewTab({ data }: { data: TenderData }) {
  const { dossier, lifecycle, document } = data;
  const decide = useDecisionPath(data);
  const facts: Array<[string, ReactNode]> = [
    [t.facts.reference, lifecycle.tender_reference],
    [t.facts.owner, dossier?.owner_name ?? texts.registry.unknownOwner],
    [t.facts.offers, dossier?.offer_count ?? data.responses.length],
    [t.facts.approver, approval(document) ?? t.noDocument],
    ...(lifecycle.selected_supplier_name
      ? ([[t.facts.supplier, lifecycle.selected_supplier_name]] as Array<[string, ReactNode]>)
      : []),
    [t.facts.created, lifecycle.created_at ? formatMoment(lifecycle.created_at) : texts.common.notProvided],
    [t.facts.updated, lifecycle.updated_at ? formatMoment(lifecycle.updated_at) : texts.common.notProvided]
  ];
  return (
    <div className="overview">
      <div>
        {dossier ? <StagePath dossier={dossier} /> : null}
        {dossier ? <DueTag {...dossier} done={dossier.stage === "awarded"} /> : null}
        <div className="actions">
          {decide ? <ButtonLink to={decide}>{t.decide}</ButtonLink> : null}
          {document.kind === "none" ? null : (
            <Link className="chip" to="?onglet=document">
              {t.seeDocument}
            </Link>
          )}
        </div>
      </div>
      <div>
        <dl className="facts">
          {facts.map(([label, value]) => (
            <Pair key={label} label={label}>
              {value}
            </Pair>
          ))}
        </dl>
        <Remarks title={t.toCheck} items={serverTexts(lifecycle.warnings)} />
      </div>
    </div>
  );
}

function Pair({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  );
}

export function DocumentTab({ document, onRetry }: { document: TenderDocument; onRetry: () => void }) {
  if (document.kind === "none") return <Blank title={t.noDocument}>{t.noDocumentDetail}</Blank>;
  if (document.kind === "unreadable") {
    return (
      <Blank alert drawing={false} title={t.documentFailed} action={<Button onClick={onRetry}>{texts.common.retry}</Button>} />
    );
  }
  if (document.kind === "version") {
    return (
      <>
        <div className="actions">
          <strong>{approval(document)}</strong>
          <Downloads run={document.run} />
        </div>
        <SpecificationSheet run={document.run} editable={false} busy={false} onChange={async () => false} />
      </>
    );
  }
  const { copy } = document;
  const sections = Array.isArray(copy.sections) ? copy.sections.map(object).filter((section) => section !== null) : [];
  return (
    <>
      <p className="notice">{t.oldDocument}</p>
      <article className="document" aria-label={t.tabs.document}>
        <h2 className="title">{text(copy.title) || t.tabs.document}</h2>
        {sections.length ? null : <DocumentBlocks blocks={textBlocks(text(copy.generated_text))} />}
        {sections.map((section, index) => (
          <section key={index}>
            <h3 className="title">{text(section.title)}</h3>
            <div className={section.needs_review ? "passage to-review" : "passage"}>
              {section.needs_review ? <p className="note">{t.toReview}</p> : null}
              <DocumentBlocks blocks={textBlocks(sectionText(section))} />
            </div>
          </section>
        ))}
      </article>
    </>
  );
}

function sectionText(section: Record<string, unknown>): string {
  const whole = text(section.text) || text(section.content) || text(section.summary);
  if (whole) return whole;
  const paragraphs = Array.isArray(section.paragraphs) ? section.paragraphs : [];
  return paragraphs.map((item) => text(object(item)?.text) || text(item)).join("\n\n");
}

/** Only the author of the tender changes the scoring; the server checks it again. */
function useCanScore({ dossier, scoring }: TenderData): boolean {
  const { permissions, user_id } = useAuth();
  if (!permissions.includes("supplier.evaluate") || scoring?.locked) return false;
  return !dossier?.owner_user_id || dossier.owner_user_id === user_id;
}

export function EvaluationTab({ data, onSaved }: { data: TenderData; onSaved: () => Promise<void> }) {
  const { evaluations, scoring } = data;
  const editable = useCanScore(data);
  if (scoring?.state === "ready") return <ScoringDetail sheet={scoring} editable={editable} onSaved={onSaved} />;
  if (!evaluations.length && data.responses.length && scoring && scoring.state !== "no_offers") {
    return <Blank title={texts.scoring.noPoints}>{texts.scoring.noPointsDetail}</Blank>;
  }
  return <FormerEvaluations evaluations={evaluations} />;
}

function FormerEvaluations({ evaluations }: { evaluations: GmailSupplierResponseEvaluation[] }) {
  if (!evaluations.length) return <Blank title={t.noEvaluation}>{t.noEvaluationDetail}</Blank>;
  return (
    <ul className="offers">
      {evaluations.map((evaluation) => {
        const unmet = evaluation.mandatory_failures.length;
        const name = evaluation.supplier_name ?? evaluation.supplier_email ?? t.unnamed;
        // The table already shows the criteria that are not met.
        const remarks = evaluation.warnings.filter((item) => !item.startsWith("Mandatory criterion failed"));
        return (
          <li key={evaluation.evaluation_id} className="panel">
            <header>
              <h2 className="title">{name}</h2>
              <span className={unmet ? "tag late" : "tag good"}>
                <Icon name={unmet ? "alert" : "check"} size={16} />
                {unmet ? t.someUnmet(unmet) : t.allMet}
              </span>
            </header>
            <table className="stack" aria-label={name}>
              <thead>
                <tr>
                  <th>{t.criterion}</th>
                  <th>{t.result}</th>
                  <th>{t.detail}</th>
                </tr>
              </thead>
              <tbody>
                {evaluation.criterion_results.map((item) => (
                  <tr key={item.criterion_id}>
                    <td>
                      <strong>{criterionName(item.criterion_name)}</strong>
                      {item.mandatory ? <small>{t.mandatory}</small> : null}
                    </td>
                    <td data-label={t.result}>
                      <span className={item.passed ? "tag good" : "tag late"}>
                        <Icon name={item.passed ? "check" : "cross"} size={16} />
                        {item.passed ? t.met : t.unmet}
                      </span>
                    </td>
                    <td>{serverText(item.explanation)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Remarks items={serverTexts(remarks)} />
          </li>
        );
      })}
    </ul>
  );
}

export function ComparisonTab({ data }: { data: TenderData }) {
  if (data.scoring?.state === "ready") {
    return (
      <>
        <p>{texts.scoring.intro}</p>
        <ScoringTable sheet={data.scoring} />
      </>
    );
  }
  return <FormerComparison data={data} />;
}

function FormerComparison({ data }: { data: TenderData }) {
  const offers = comparedOffers(data);
  if (!offers.length) {
    return (
      <Blank title={t.noComparison}>{data.evaluations.length === 1 ? t.noComparisonOne : t.noComparisonDetail}</Blank>
    );
  }
  const missing = <span className="quiet">{texts.common.notProvided}</span>;
  const [supplier, price, delay, warranty, unmet] = a.offerColumns;
  return (
    <>
      <p>{data.comparison ? t.comparisonNote : t.oldComparison}</p>
      <table className="stack" aria-label={t.tabs.comparaison}>
        <thead>
          <tr>
            {a.offerColumns.map((column) => (
              <th key={column}>{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {offers.map((offer) => (
            <tr key={offer.id}>
              <td data-label={supplier}>
                <strong>{offer.name ?? t.unnamed}</strong>
              </td>
              <td data-label={price}>{offer.price === null ? missing : formatMoney(offer.price, offer.currency)}</td>
              <td data-label={delay}>{offer.days === null ? missing : a.days(offer.days)}</td>
              <td data-label={warranty}>{offer.months === null ? missing : a.months(offer.months)}</td>
              <td data-label={unmet}>{offer.unmet ?? missing}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <Remarks title={t.warnings} items={serverTexts(data.comparison?.comparison_warnings ?? [])} />
    </>
  );
}

export function ProposalTab({ data, onSaved }: { data: TenderData; onSaved: () => Promise<void> }) {
  const editable = useCanScore(data);
  if (data.scoring?.state === "ready") {
    return <ScoringProposal sheet={data.scoring} editable={editable} onSaved={onSaved} />;
  }
  return <FormerProposal data={data} />;
}

function FormerProposal({ data }: { data: TenderData }) {
  const proposal = proposalOf(data);
  if (!proposal) return <Blank title={t.noProposal}>{t.noProposalDetail}</Blank>;
  return (
    <div className="proposal">
      <p className="kicker">{t.proposal}</p>
      <h2 className="big">{proposal.supplier ?? t.proposalNone}</h2>
      <p className="lead">{t.proposalNote}</p>
      {proposal.reasons.length ? (
        <div className="remarks good">
          <h3 className="title">{t.reasons}</h3>
          <ul>
            {serverTexts(proposal.reasons).map((item) => (
              <li key={item}>
                <Icon name="check" size={18} />
                {item}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <Remarks title={t.warnings} items={serverTexts(proposal.warnings)} />
      <Remarks title={t.blocked} items={serverTexts(proposal.blocked)} />
    </div>
  );
}

export function DecisionsTab({ data }: { data: TenderData }) {
  const { validation, document } = data;
  const decide = useDecisionPath(data);
  const decision = validation?.decision;
  const award = data.trace.final_decision;
  const awardName = text(object(award?.metadata)?.decided_by_name) || text(award?.decided_by) || t.unknownPerson;
  return (
    <ul className="offers">
      <li className="panel">
        <h2 className="title">{t.documentDecision}</h2>
        <p>{approval(document) ?? t.noDocument}</p>
      </li>
      <li className="panel">
        <h2 className="title">{t.supplierDecision}</h2>
        {!validation ? (
          <p>{t.notRequested}</p>
        ) : decision ? (
          <>
            <p>
              {t.decided(
                a.statuses[validation.status] ?? validation.status,
                decision.decided_by_name ?? decision.decided_by ?? t.unknownPerson,
                decision.decided_at ? formatDay(decision.decided_at) : null
              )}
            </p>
            {decision.comments ? <blockquote>{decision.comments}</blockquote> : null}
          </>
        ) : (
          <p>{t.pending}</p>
        )}
        {decide ? <ButtonLink to={decide}>{t.decide}</ButtonLink> : null}
      </li>
      <li className="panel">
        <h2 className="title">{t.awardDecision}</h2>
        {award ? (
          <>
            <p>
              {t.decided(
                a.awards[text(award.decision_status)] ?? text(award.decision_status),
                awardName,
                text(award.created_at) ? formatDay(text(award.created_at)) : null
              )}
            </p>
            {text(award.selected_supplier_name) ? (
              <p>
                <strong>{text(award.selected_supplier_name)}</strong>
              </p>
            ) : null}
            {text(award.comments) ? <blockquote>{text(award.comments)}</blockquote> : null}
          </>
        ) : (
          <p>{t.noAward}</p>
        )}
      </li>
    </ul>
  );
}

export function ActivityTab({ data }: { data: TenderData }) {
  const items = [
    ...data.trace.pipeline_events.map((event) => ({
      id: event.event_id ?? `${event.event_type}-${event.created_at}`,
      label: texts.events[event.event_type] ?? event.event_type,
      at: event.created_at,
      who: author(event.payload?.requested_by)
    })),
    ...data.workflowEvents.map((event) => ({
      id: event.event_id,
      label: `${texts.automaticSteps[event.stage] ?? event.stage} : ${texts.automaticStates[event.status] ?? event.status}`,
      at: event.completed_at ?? event.started_at,
      who: t.automatic
    })),
    ...actionHistory(data.audit)
  ];
  return items.length ? <Timeline items={items} /> : <Blank title={t.noActivity}>{t.noActivityDetail}</Blank>;
}
