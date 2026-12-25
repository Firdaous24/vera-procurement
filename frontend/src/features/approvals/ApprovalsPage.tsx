import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { evaApi } from "../../api/client";
import { Icon } from "../../design/Icon";
import { Blank, Button, Failure, Pages, Skeleton } from "../../design/ui";
import { VeraSays } from "../../design/Vera";
import { usePageTitle } from "../../design/headerSlot";
import { serverTexts } from "../../serverTexts";
import { errorText, formatDay, formatMoney } from "../../utils/format";
import { texts } from "../../texts";
import type { AISpecificationRun, Approval, ApprovalGroup, ApprovalList } from "../../types/api";
import { buildSpecificationDocument } from "../assistant/document";
import { DoubtList } from "../assistant/Doubts";
import { DocumentBlocks } from "../assistant/document/DocumentBlocks";
import { Remarks } from "../tender/Remarks";
import { SentScoring } from "../tender/ScoringViews";
import { AwardForm, DecisionForm } from "./DecisionForms";
import "../assistant/assistant.css";
import "./approvals.css";

const t = texts.approvals;
const PAGE_SIZE = 20;

/** The decisions waiting for a validator, and those already taken. */
export function ApprovalsPage() {
  usePageTitle(t.title);
  const [params, setParams] = useSearchParams();
  const group: ApprovalGroup = params.get("vue") === "traitees" ? "decided" : "pending";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [list, setList] = useState<ApprovalList | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [refused, setRefused] = useState(false);
  const sheet = useRef<HTMLDivElement>(null);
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
  const selected = wanted
    ? // Never put another request in the place of the one that was asked for.
      approvals.find((item) => item.validation_id === wanted) ?? null
    : approvals[0] ?? null;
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
    setRefused(false);
    setMessage(text);
    // The award of an approved choice comes next: only then the request stays open.
    if (approval.kind !== "supplier_choice" || approval.step === "award")
      setParams((current) => {
        const next = new URLSearchParams(current);
        next.delete("id");
        return next;
      }, { replace: true });
    if (approval.workflow_id && approval.step === "decide") await resume(approval.workflow_id);
    await load();
  }

  // The own requests of the reader wait for somebody else.
  const mine = (list?.pagination.total ?? 0) - approvals.filter((item) => item.is_own_request).length;
  const sentence = error
    ? t.unreachable
    : !list
      ? texts.common.loading
      : group === "decided"
        ? t.past
        : mine > 0
          ? t.waiting(mine)
          : t.calm;

  function choose(approval: Approval) {
    open({ id: approval.validation_id });
    // On a phone the request opens below the list.
    if (window.matchMedia?.("(max-width: 900px)").matches) sheet.current?.scrollIntoView?.({ block: "start" });
  }

  return (
    <div className="v split approvals">
      <section className="talk" aria-label={t.title}>
        <h1 className="sr">{t.title}</h1>
        <VeraSays mood={message && !refused ? "smile" : list || error ? "rest" : "think"}>{sentence}</VeraSays>
        <div className="switch" role="group" aria-label={t.title}>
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
        <p className={refused ? "feedback wrong" : "feedback"} role="status">
          {message ? <Icon name={refused ? "alert" : "check"} size={18} /> : null}
          {message}
        </p>
        {stoppedWorkflow ? (
          <div className="notice wrong" role="alert">
            <p>{t.workflowStopped}</p>
            <button type="button" className="chip" onClick={() => void resume(stoppedWorkflow)}>
              {t.resume}
            </button>
          </div>
        ) : null}
        <ul className="requests" aria-label={t.listLabel}>
          {approvals.map((item) => (
            <li key={item.validation_id}>
              <button type="button" aria-current={item === selected || undefined} onClick={() => choose(item)}>
                <span className="quiet">{t.kinds[item.kind]}</span>
                <strong>{titleOf(item)}</strong>
                <span>{item.step ? t.steps[item.step] : statusOf(item)}</span>
              </button>
            </li>
          ))}
        </ul>
        <Pages page={page} pages={pages} onChange={(next) => open({ page: String(next), id: null })} />
      </section>
      <div className="sheet" ref={sheet}>
        {error ? (
          <Failure title={t.unreachable} message={error} onRetry={() => void load()} />
        ) : !list ? (
          <Skeleton />
        ) : selected ? (
          <Detail
            key={`${selected.validation_id}-${selected.step}`}
            approval={selected}
            onRecorded={(text) => recorded(selected, text)}
            onRefused={async (reason) => {
              await load();
              setRefused(true);
              setMessage(reason);
            }}
          />
        ) : approvals.length ? (
          <Blank title={t.choose} />
        ) : (
          <Blank title={t.empty[group]}>{t.emptyDetail}</Blank>
        )}
      </div>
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
    <section className="request" aria-label={titleOf(approval)}>
      <header>
        <p className="quiet">
          {t.kinds[approval.kind]}
          {approval.document?.version_number ? `, ${t.version(approval.document.version_number).toLowerCase()}` : ""}
        </p>
        <h2 className="big">{titleOf(approval)}</h2>
        <p className="quiet">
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
      {approval.document && approval.step === "decide" ? <DoubtList sessionId={approval.document.session_id} /> : null}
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
    <div className="panel outcome">
      <strong>{label}</strong>
      <span className="quiet">{t.decidedBy(by, formatDay(at))}</span>
      {comments ? <q>{comments}</q> : null}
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
      <Blank alert drawing={false} title={t.document} action={<Button onClick={load}>{texts.common.retry}</Button>}>
        {t.documentError}
      </Blank>
    );
  }
  if (!run) return <Skeleton />;
  const content = buildSpecificationDocument(run);
  return (
    <article className="document" aria-label={t.document} tabIndex={0}>
      {content.sections.map((section) => (
        <section key={section.id}>
          <h3 className="title">{section.title}</h3>
          {section.passages.map((passage) => (
            <div key={passage.id} className="passage">
              <DocumentBlocks blocks={passage.blocks} />
            </div>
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
      {approval.offers_changed ? (
        <p className="notice wrong" role="alert">
          {texts.scoring.changedSince}
        </p>
      ) : null}
      {approval.proposed_supplier ? <p className="notice">{t.proposal(approval.proposed_supplier)}</p> : null}
      {approval.scoring ? (
        <>
          <h3 className="title">{texts.scoring.kept}</h3>
          <SentScoring sheet={approval.scoring} />
        </>
      ) : approval.offers.length ? (
        <div>
          <h3 className="title">{t.offers}</h3>
          <table className="stack">
            <caption className="sr">{t.offers}</caption>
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
                  <td>
                    <strong>{offer.supplier_name ?? offer.supplier_email ?? texts.common.notProvided}</strong>
                  </td>
                  <td data-label={t.offerColumns[1]}>{known(offer.total_price, (value) => formatMoney(value, offer.currency))}</td>
                  <td data-label={t.offerColumns[2]}>{known(offer.delivery_days, t.days)}</td>
                  <td data-label={t.offerColumns[3]}>{known(offer.warranty_months, t.months)}</td>
                  <td data-label={t.offerColumns[4]}>{known(offer.unmet_requirements, String)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>{t.noOffers}</p>
      )}
      <Remarks title={t.warnings} items={serverTexts(approval.warnings)} />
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
