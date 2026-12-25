import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { Blank, ButtonLink, Failure, Skeleton } from "../../design/ui";
import { PageHead } from "../../design/Vera";
import { texts } from "../../texts";
import { errorText } from "../../utils/format";
import { dossierPath } from "../home/taskView";
import { ActivityTab, ComparisonTab, DecisionsTab, DocumentTab, EvaluationTab, OverviewTab, ProposalTab } from "./tabs";
import { loadTender, NotSavedYet, type TenderData } from "./tenderData";
import { OffersTab } from "./OffersTab";
import "../assistant/assistant.css";
import "./tender.css";

const t = texts.tender;

type Tab = keyof typeof t.tabs;
const tabs = Object.keys(t.tabs) as Tab[];

export function TenderPage() {
  const { tenderReference = "" } = useParams();
  return <Tender key={tenderReference} reference={tenderReference} />;
}

function Tender({ reference }: { reference: string }) {
  const [data, setData] = useState<TenderData | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [reading, setReading] = useState(true);
  const [address] = useSearchParams();
  const asked = address.get("onglet") as Tab | null;
  const tab = asked && tabs.includes(asked) ? asked : "apercu";

  const load = useCallback(async () => {
    setReading(true);
    try {
      setData(await loadTender(reference));
      setError(null);
    } catch (reason) {
      setError(reason);
    } finally {
      setReading(false);
    }
  }, [reference]);
  useEffect(() => void load(), [load]);

  if (!data || error) {
    return (
      <div className="v page tender">
        <PageHead title={reference} mood={reading ? "think" : "rest"} sentence={reading ? t.loading : problemTitle(error)}>
          <Link className="chip" to="/admin/tenders">
            {t.back}
          </Link>
        </PageHead>
        <section className="sheet">
          {reading ? <Skeleton /> : <Problem error={error} reference={reference} onRetry={() => void load()} />}
        </section>
      </div>
    );
  }

  const step = data.dossier?.next_step;
  const stepText = step ? texts.steps[step] : null;
  return (
    <div className="v page tender">
      <PageHead
        title={data.dossier?.title ?? texts.registry.untitled}
        mood={reading ? "think" : "rest"}
        sentence={stepText ? t.next(stepText) : t.noNext}
      >
        <Link className="chip" to="/admin/tenders">
          {t.back}
        </Link>
        <button type="button" className="link" disabled={reading} onClick={() => void load()}>
          {t.refresh}
        </button>
      </PageHead>
      <Tabs current={tab} offers={data.dossier?.offer_count || data.responses.length} />
      <section className="sheet" aria-label={t.tabs[tab]}>
        {tab === "apercu" ? <OverviewTab data={data} /> : null}
        {tab === "document" ? <DocumentTab document={data.document} onRetry={() => void load()} /> : null}
        {tab === "offres" ? <OffersTab data={data} reference={reference} onLinked={load} /> : null}
        {tab === "evaluation" ? <EvaluationTab data={data} onSaved={load} /> : null}
        {tab === "comparaison" ? <ComparisonTab data={data} /> : null}
        {tab === "proposition" ? <ProposalTab data={data} onSaved={load} /> : null}
        {tab === "validation" ? <DecisionsTab data={data} /> : null}
        {tab === "activite" ? <ActivityTab data={data} /> : null}
      </section>
    </div>
  );
}

function Tabs({ current, offers }: { current: Tab; offers: number }) {
  const here = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    // On a phone the row scrolls: keep the open part in sight.
    here.current?.scrollIntoView?.({ block: "nearest", inline: "center" });
  }, [current]);
  return (
    <nav className="tabs" aria-label={t.sections}>
      {tabs.map((tab) => (
        <Link
          key={tab}
          ref={tab === current ? here : undefined}
          to={{ search: tab === "apercu" ? "" : `?onglet=${tab}` }}
          replace
          aria-current={tab === current ? "page" : undefined}
        >
          {t.tabs[tab]}
          {tab === "offres" && offers ? <span className="count">{offers}</span> : null}
        </Link>
      ))}
    </nav>
  );
}

function isMissing(error: unknown): boolean {
  return error instanceof NotSavedYet || (error instanceof ApiError && error.status === 404);
}

function problemTitle(error: unknown): string {
  return isMissing(error) ? `${t.missing}.` : `${t.failed}.`;
}

function Problem({ error, reference, onRetry }: { error: unknown; reference: string; onRetry: () => void }) {
  if (error instanceof NotSavedYet) {
    return (
      <Blank title={texts.registry.notYet} action={<ButtonLink to={dossierPath(error.dossier)}>{t.toInterview}</ButtonLink>} />
    );
  }
  if (isMissing(error)) {
    return (
      <Blank alert title={t.missing} drawing={false} action={<ButtonLink to="/admin/tenders">{t.back}</ButtonLink>}>
        {t.missingDetail(reference)}
      </Blank>
    );
  }
  return <Failure title={t.failed} message={`${errorText(error)} ${t.failedDetail}`} onRetry={onRetry} />;
}
