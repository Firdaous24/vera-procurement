import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { evaApi } from "../../api/client";
import { errorText, formatDay, formatMoney } from "../../utils/format";
import { texts } from "../../texts";
import type { AISpecificationRun, Approval, ApprovalGroup, ApprovalList } from "../../types/api";
import { buildSpecificationDocument } from "../assistant/document";
import { DocumentBlocks } from "../assistant/document/DocumentBlocks";
import { AwardForm, DecisionForm } from "./DecisionForms";

const t = texts.approvals;
const PAGE_SIZE = 20;

/** The decisions waiting for a validator, and those already taken. */
export function ApprovalsPage() {
  const [params, setParams] = useSearchParams();
  const group: ApprovalGroup = params.get("vue") === "traitees" ? "decided" : "pending";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [list, setList] = useState<ApprovalList | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [stoppedWorkflow, setStoppedWorkflow] = useState<string | null>(null);
  const requests = useRef(0);

  const load = useCallback(async () => {
    const request = ++requests.current;
    setError("");
    try {
      const next = await evaApi.getApprovals({ group, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE });
      if (request === requests.current) setList(next);
    } catch (reason) {
      if (request === requests.current) setError(errorText(reason));
    }
  }, [group, page]);

  useEffect(() => {
    setList(null);
    void load();
  }, [load]);

  const approvals = list?.approvals ?? [];
  const wanted = params.get("id");
  const selected = approvals.find((item) => item.validation_id === wanted) ?? approvals[0] ?? null;
  const pages = Math.max(1, Math.ceil((list?.pagination.total ?? 0) / PAGE_SIZE));

  function open(changes: Record<string, string | null>) {
    setMessage("");
    setParams((current) => {
      const next = new URLSearchParams(current);
      for (const [key, value] of Object.entries(changes)) {
        if (value === null) next.delete(key);
        else next.set(key, value);
      }
      return next;
    });
  }

  async function resume(workflowId: string) {
    try {
      await evaApi.resumeWorkflow(workflowId, { human_action: { type: "validation_decision_recorded" } });
      setStoppedWorkflow(null);
    } catch {
      setStoppedWorkflow(workflowId);
    }
  }

  async function recorded(approval: Approval, text: string) {
    setMessage(text);
    // The approved supplier choice stays selected: its award comes next.
    if (approval.workflow_id && approval.step === "decide") await resume(approval.workflow_id);
    await load();
  }

  return (
    <div className="approvals">
      <header className="approvals-head">
        <h1>{t.title}</h1>
        <p>{t.intro}</p>
        <div className="tabs" role="group" aria-label={t.title}>
          {(["pending", "decided"] as const).map((item) => (
            <button
              key={item}
              type="button"
              aria-pressed={group === item}
              onClick={() => open({ vue: item === "decided" ? "traitees" : null, page: null, id: null })}
            >
              {t.groups[item]}
              {group === item && list ? ` (${list.pagination.total})` : ""}
            </button>
          ))}
        </div>
      </header>

      <p className="approvals-message" role="status">
        {message}
      </p>
      {stoppedWorkflow ? (
        <div className="notice" role="alert">
          <p>{t.workflowStopped}</p>
          <button type="button" onClick={() => void resume(stoppedWorkflow)}>
            {t.resume}
          </button>
        </div>
      ) : null}
      {error ? (
        <div className="notice" role="alert">
          <p>{error}</p>
          <button type="button" onClick={() => void load()}>
            {texts.common.retry}
          </button>
        </div>
      ) : null}

      {!list && !error ? <p role="status">{texts.common.loading}</p> : null}
      {list && !approvals.length ? <p className="approvals-empty">{t.empty[group]}</p> : null}
      {selected ? (
        <div className="approvals-body">
          <div>
            <ul className="approvals-list">
              {approvals.map((item) => (
                <li key={item.validation_id}>
                  <button
                    type="button"
                    aria-current={item === selected || undefined}
                    onClick={() => open({ id: item.validation_id })}
                  >
                    <small>{t.kinds[item.kind]}</small>
                    <strong>{titleOf(item)}</strong>
                    <span>{item.step ? t.steps[item.step] : statusOf(item)}</span>
                  </button>
                </li>
              ))}
            </ul>
            {pages > 1 ? (
              <nav className="pages" aria-label={texts.common.page(page, pages)}>
                <button type="button" disabled={page <= 1} onClick={() => open({ page: String(page - 1), id: null })}>
                  {texts.common.previous}
                </button>
                <span>{texts.common.page(page, pages)}</span>
                <button type="button" disabled={page >= pages} onClick={() => open({ page: String(page + 1), id: null })}>
                  {texts.common.next}
                </button>
              </nav>
            ) : null}
          </div>
          <Detail
            key={`${selected.validation_id}-${selected.step}`}
            approval={selected}
            onRecorded={(text) => recorded(selected, text)}
            onRefused={async (reason) => {
              await load();
              setMessage(reason);
            }}
          />
        </div>
      ) : null}
    </div>
  );
}

function Detail({
  approval,
  onRecorded,
  onRefused
}: {
  approval: Approval;
  onRecorded: (message: string) => Promise<void>;
  onRefused: (reason: string) => Promise<void>;
}) {
  // A document can only be judged once it has been read.
  const [readable, setReadable] = useState(approval.kind !== "specification");
  return (
    <section className="approvals-detail" aria-label={titleOf(approval)}>
      <header>
        <small>
          {t.kinds[approval.kind]}
          {approval.document?.version_number ? `, ${t.version(approval.document.version_number).toLowerCase()}` : ""}
        </small>
        <h2>{titleOf(approval)}</h2>
        <p>
          {approval.tender_reference ? `${approval.tender_reference}. ` : ""}
          {t.requestedBy(approval.requested_by_name ?? t.unknownRequester, formatDay(approval.requested_at))}
        </p>
      </header>
      {approval.decision ? (
        <Outcome
          label={t.statuses[approval.status] ?? approval.status}
          by={approval.decision.decided_by_name}
          at={approval.decision.decided_at}
          comments={approval.decision.comments}
        />
      ) : null}
      {approval.award ? (
        <Outcome
          label={[t.awards[approval.award.decision_status], approval.award.selected_supplier_name].filter(Boolean).join(" : ")}
          by={approval.award.decided_by_name}
          at={approval.award.decided_at}
          comments={approval.award.comments}
        />
      ) : null}
      {approval.is_own_request && approval.step ? <p className="notice">{t.ownRequest}</p> : null}
      {approval.document ? <SubmittedText document={approval.document} onRead={() => setReadable(true)} /> : null}
      {approval.kind === "supplier_choice" ? <Offers approval={approval} /> : null}
      {!approval.is_own_request && approval.step === "decide" && readable ? (
        <DecisionForm approval={approval} onRecorded={onRecorded} onRefused={onRefused} />
      ) : null}
      {!approval.is_own_request && approval.step === "award" ? (
        <AwardForm approval={approval} onRecorded={onRecorded} onRefused={onRefused} />
      ) : null}
    </section>
  );
}

function Outcome({ label, by, at, comments }: { label: string; by: string; at: string; comments: string }) {
  return (
    <div className="approvals-outcome">
      <strong>{label}</strong>
      <span>{t.decidedBy(by, formatDay(at))}</span>
      {comments ? <p>{comments}</p> : null}
    </div>
  );
}

function SubmittedText({ document, onRead }: { document: NonNullable<Approval["document"]>; onRead: () => void }) {
  const [run, setRun] = useState<AISpecificationRun | null>(null);
  const [failed, setFailed] = useState(false);
  const { session_id, generation_id } = document;
  const read = useRef(onRead);

  const load = useCallback(() => {
    setFailed(false);
    evaApi
      .getSpecification(session_id, generation_id)
      .then((value) => {
        setRun(value);
        read.current();
      })
      .catch(() => setFailed(true));
  }, [session_id, generation_id]);
  useEffect(load, [load]);

  if (failed) {
    return (
      <div className="notice" role="alert">
        <p>{t.documentError}</p>
        <button type="button" onClick={load}>
          {texts.common.retry}
        </button>
      </div>
    );
  }
  if (!run) return <p role="status">{texts.common.loading}</p>;
  const content = buildSpecificationDocument(run);
  return (
    <article className="approvals-text" aria-label={t.document} tabIndex={0}>
      {content.sections.map((section) => (
        <section key={section.id}>
          <h3>{section.title}</h3>
          {section.passages.map((passage) => (
            <DocumentBlocks key={passage.id} blocks={passage.blocks} />
          ))}
        </section>
      ))}
    </article>
  );
}

function Offers({ approval }: { approval: Approval }) {
  const known = (value: number | null, format: (value: number) => string) =>
    value === null ? texts.common.notProvided : format(value);
  return (
    <>
      {approval.proposed_supplier ? <p>{t.proposal(approval.proposed_supplier)}</p> : null}
      {approval.offers.length ? (
        <div className="table-scroll" tabIndex={0} role="region" aria-label={t.offers}>
          <table>
            <caption>{t.offers}</caption>
            <thead>
              <tr>
                {t.offerColumns.map((column) => (
                  <th key={column} scope="col">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {approval.offers.map((offer, index) => (
                <tr key={`${offer.supplier_email}-${index}`}>
                  <th scope="row">{offer.supplier_name ?? offer.supplier_email ?? texts.common.notProvided}</th>
                  <td>{known(offer.total_price, (value) => formatMoney(value, offer.currency))}</td>
                  <td>{known(offer.delivery_days, t.days)}</td>
                  <td>{known(offer.warranty_months, t.months)}</td>
                  <td>{known(offer.unmet_requirements, String)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>{t.noOffers}</p>
      )}
      {approval.warnings.length ? (
        <div>
          <strong>{t.warnings}</strong>
          <ul className="bullets">
            {approval.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {approval.tender_reference ? (
        <Link to={`/admin/tenders/${encodeURIComponent(approval.tender_reference)}`}>{t.openTender}</Link>
      ) : null}
    </>
  );
}

function titleOf(approval: Approval): string {
  if (approval.kind === "supplier_choice") return t.supplierTitle(approval.tender_reference);
  return approval.title || approval.tender_reference || t.kinds[approval.kind];
}

function statusOf(approval: Approval): string {
  return (approval.award ? t.awards[approval.award.decision_status] : t.statuses[approval.status]) ?? approval.status;
}
