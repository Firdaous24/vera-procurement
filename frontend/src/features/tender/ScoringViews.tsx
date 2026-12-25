import { useState, type FormEvent, type ReactNode } from "react";
import { evaApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { Icon } from "../../design/Icon";
import { showMessage } from "../../design/toastStore";
import { Button } from "../../design/ui";
import { texts } from "../../texts";
import type { OfferScoring, ScoreLine, ScoredOffer } from "../../types/api";
import { errorText, formatDay } from "../../utils/format";
import { Remarks } from "./Remarks";
import "./scoring.css";
import { explanation, measure, missingNames, number, operation, points, remarks, weight } from "./scoring";

const t = texts.scoring;
const entryKeys = { price: "price", delay: "delivery_days", warranty: "warranty_months" } as const;

type Editing = {
  /** Only the author of the tender, while no decision is expected. */
  editable: boolean;
  onSaved: () => Promise<void>;
};

/** The points of the document, the offers in rows, and the total. */
export function ScoringTable({ sheet }: { sheet: OfferScoring }) {
  return (
    <>
      <table className="stack scoring" aria-label={t.table}>
        <thead>
          <tr>
            <th scope="col">{t.offer}</th>
            {sheet.criteria.map((item) => (
              <th key={item.id} scope="col">
                {item.name}
                <small>{t.over(weight(item.weight))}</small>
              </th>
            ))}
            <th scope="col">
              {t.total}
              <small>{t.over(weight(100))}</small>
            </th>
          </tr>
        </thead>
        <tbody>
          {sheet.offers.map((offer) => (
            <tr key={offer.response_id}>
              <td>
                <strong>{offer.supplier_name ?? texts.tender.unnamed}</strong>
                <OfferState offer={offer} sheet={sheet} />
              </td>
              {offer.lines.map((line, index) => (
                <td key={line.criterion_id} data-label={t.cell(sheet.criteria[index].name, weight(line.weight))}>
                  {line.points === null ? <span className="quiet">{offer.excluded ? "–" : t.toComplete}</span> : number(line.points)}
                </td>
              ))}
              <td data-label={t.cell(t.total, weight(100))}>
                {offer.total === null ? <span className="quiet">{t.noTotal}</span> : <strong>{number(offer.total)}</strong>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <Remarks title={texts.tender.toCheck} items={remarks(sheet)} />
    </>
  );
}

function OfferState({ offer, sheet }: { offer: ScoredOffer; sheet: OfferScoring }) {
  if (offer.excluded) return <small>{t.excluded}</small>;
  if (offer.missing.length) return <small>{t.missing(missingNames(offer, sheet))}</small>;
  return null;
}

/** Every line of every offer: the value, the operation, the origin. */
export function ScoringDetail({ sheet, editable, onSaved }: { sheet: OfferScoring } & Editing) {
  return (
    <>
      <p>{sheet.conditions ? t.conditions(sheet.conditions) : t.detailIntro}</p>
      {sheet.locked ? <p className="notice">{t.locked[sheet.locked]}</p> : null}
      <OfferDetails sheet={sheet} editable={editable} onSaved={onSaved} />
      <Remarks title={texts.tender.toCheck} items={remarks(sheet)} />
    </>
  );
}

function OfferDetails({ sheet, editable, onSaved }: { sheet: OfferScoring } & Editing) {
  return (
    <ul className="scored">
      {sheet.offers.map((offer) => (
        <li key={offer.response_id} className="panel">
          <OfferDetail offer={offer} sheet={sheet} editable={editable} onSaved={onSaved} />
        </li>
      ))}
    </ul>
  );
}

/** The calculation as it was sent with a request: it can only be read. */
export function SentScoring({ sheet }: { sheet: OfferScoring }) {
  return (
    <>
      <ScoringTable sheet={sheet} />
      <OfferDetails sheet={sheet} editable={false} onSaved={async () => undefined} />
    </>
  );
}

function OfferDetail({ offer, sheet, editable, onSaved }: { offer: ScoredOffer; sheet: OfferScoring } & Editing) {
  const [open, setOpen] = useState<string | null>(null);
  const name = offer.supplier_name ?? texts.tender.unnamed;
  const close = () => setOpen(null);
  const saved = async () => {
    await onSaved();
    close();
  };
  const verdict = offer.excluded ?? offer.accepted;
  return (
    <>
      <header>
        <h2 className="title">{name}</h2>
        <span className={offer.total === null ? "tag late" : "tag good"}>
          <Icon name={offer.total === null ? "alert" : "check"} size={16} />
          {offer.excluded ? t.excluded : offer.total === null ? t.incompleteTag : t.totalOf(points(offer.total))}
        </span>
      </header>
      <ul className="score-lines" aria-label={t.linesOf(name)}>
        {offer.lines.map((line, index) => {
          const criterion = sheet.criteria[index];
          return (
            <li key={line.criterion_id}>
              <div>
                <strong>{criterion.name}</strong>
                <span>{line.value === null ? null : measure(line, line.value, sheet)}</span>
                <span className={line.points === null ? "quiet" : undefined}>
                  {offer.excluded ? "–" : line.points === null ? t.toComplete : (operation(line) ?? points(line.points))}
                </span>
              </div>
              {explanation(line, sheet).map((item) => (
                <p key={item} className="quiet">
                  {item}
                </p>
              ))}
              {open === line.criterion_id ? (
                <ValueForm line={line} name={criterion.name} offer={offer} sheet={sheet} onCancel={close} onSaved={saved} />
              ) : editable && !offer.excluded ? (
                <button
                  type="button"
                  className={line.points === null ? "chip" : "link"}
                  aria-label={t.editLabel(editText(line), criterion.name, name)}
                  onClick={() => setOpen(line.criterion_id)}
                >
                  {editText(line)}
                </button>
              ) : null}
            </li>
          );
        })}
        {sheet.conditions || verdict ? (
          <li>
            <div>
              <strong>{t.conditionsTitle}</strong>
              <span>{offer.excluded ? t.refusedConditions : offer.accepted ? t.acceptedConditions : t.toComplete}</span>
            </div>
            {verdict ? <p className="quiet">{t.entered(verdict.by, formatDay(verdict.at), verdict.comment)}</p> : null}
            {open === "conditions" ? (
              <ConditionsForm offer={offer} sheet={sheet} onCancel={close} onSaved={saved} />
            ) : editable ? (
              <button
                type="button"
                className={verdict ? "link" : "chip"}
                aria-label={t.editLabel(verdict ? t.change : t.check, t.conditionsTitle, name)}
                onClick={() => setOpen("conditions")}
              >
                {verdict ? t.change : t.check}
              </button>
            ) : null}
          </li>
        ) : null}
      </ul>
    </>
  );
}

function editText(line: ScoreLine): string {
  if (line.kind === "human") return line.points === null ? t.judge : t.change;
  return line.points === null ? t.complete : t.correct;
}

type FormProps = { offer: ScoredOffer; sheet: OfferScoring; onCancel: () => void; onSaved: () => Promise<void> };

function ValueForm({ line, name, offer, sheet, onCancel, onSaved }: FormProps & { line: ScoreLine; name: string }) {
  const [value, setValue] = useState(line.value === null ? "" : String(line.value).replace(".", ","));
  const [comment, setComment] = useState(line.entry?.comment ?? "");
  const { saving, error, save } = useSave(offer, sheet, onSaved);
  const human = line.kind === "human";
  const key = line.kind === "human" ? `note:${line.criterion_id}` : entryKeys[line.kind];
  const amount = value.trim() ? Number(value.replace(/[\s\u202f\u00a0]/g, "").replace(",", ".")) : NaN;

  function submit(event: FormEvent) {
    event.preventDefault();
    void save(key, amount, comment);
  }

  return (
    <form className="form" onSubmit={submit}>
      <label className="field">
        {human ? t.noteOf(name) : t.valueOf[line.kind as "price"](sheet.price_basis === "ttc" ? "TTC" : "HT", sheet.currency ?? "MAD")}
        <input inputMode="decimal" value={value} required autoFocus onChange={(event) => setValue(event.target.value)} />
      </label>
      <label className="field">
        {human ? t.why : t.origin}
        <input value={comment} maxLength={1000} required onChange={(event) => setComment(event.target.value)} />
      </label>
      <FormFoot error={error} saving={saving} ready={Number.isFinite(amount) && Boolean(comment.trim())} onCancel={onCancel}>
        {line.entry ? (
          <button type="button" className="link" disabled={saving} onClick={() => void save(key, null, "")}>
            {t.takeBack}
          </button>
        ) : null}
      </FormFoot>
    </form>
  );
}

function ConditionsForm({ offer, sheet, onCancel, onSaved }: FormProps) {
  const [choice, setChoice] = useState<boolean | null>(offer.excluded ? false : offer.accepted ? true : null);
  const [comment, setComment] = useState((offer.excluded ?? offer.accepted)?.comment ?? "");
  const { saving, error, save } = useSave(offer, sheet, onSaved);
  return (
    <form
      className="form"
      onSubmit={(event) => {
        event.preventDefault();
        void save("conditions", choice, comment);
      }}
    >
      <fieldset>
        <legend>{sheet.conditions || t.conditionsTitle}</legend>
        <div className="cards">
          {([true, false] as const).map((item) => (
            <label key={String(item)} className="card">
              <input type="radio" name={`conditions-${offer.response_id}`} checked={choice === item} onChange={() => setChoice(item)} />
              <Icon name={item ? "check" : "cross"} />
              <span>{item ? t.acceptedConditions : t.refusedConditions}</span>
            </label>
          ))}
        </div>
      </fieldset>
      {choice === false ? <p className="notice">{t.exclusionNote}</p> : null}
      <label className="field">
        {t.proof}
        <input value={comment} maxLength={1000} required onChange={(event) => setComment(event.target.value)} />
      </label>
      <FormFoot error={error} saving={saving} ready={choice !== null && Boolean(comment.trim())} onCancel={onCancel} />
    </form>
  );
}

function FormFoot({
  error,
  saving,
  ready,
  onCancel,
  children
}: {
  error: string;
  saving: boolean;
  ready: boolean;
  onCancel: () => void;
  children?: ReactNode;
}) {
  return (
    <>
      <p className="quiet">{t.signature(useAuth().display_name)}</p>
      {error ? (
        <p className="feedback wrong" role="alert">
          {error}
        </p>
      ) : null}
      <div className="actions">
        <Button small type="submit" icon="check" busy={saving} disabled={!ready}>
          {t.save}
        </Button>
        {children}
        <button type="button" className="link" onClick={onCancel}>
          {texts.tender.cancel}
        </button>
      </div>
    </>
  );
}

function useSave(offer: ScoredOffer, sheet: OfferScoring, onSaved: () => Promise<void>) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save(key: string, value: number | boolean | null, comment: string) {
    setSaving(true);
    setError("");
    try {
      await evaApi.enterOfferScore(sheet.tender_reference, { response_id: offer.response_id, key, value, comment: comment.trim() });
      showMessage(value === null ? t.takenBack : t.saved);
      await onSaved();
    } catch (problem) {
      setError(errorText(problem));
      setSaving(false);
    }
  }
  return { saving, error, save };
}

/** Which offer comes first, why, and the request to a validator. */
export function ScoringProposal({ sheet, editable, onSaved }: { sheet: OfferScoring } & Editing) {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const { proposal } = sheet;
  if (!proposal) return null;
  const complete = sheet.offers.some((offer) => offer.total !== null);
  const chosen = sheet.offers.find((offer) => offer.response_id === proposal.response_id);

  async function ask() {
    setSending(true);
    setError("");
    try {
      await evaApi.requestSupplierDecision(sheet.tender_reference);
      showMessage(t.asked);
      await onSaved();
    } catch (problem) {
      setError(errorText(problem));
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="proposal">
      <p className="kicker">{t.states[proposal.status]}</p>
      <h2 className="big">{proposal.supplier_name ?? texts.tender.proposalNone}</h2>
      <p className="lead">{t.proposalNote}</p>
      {chosen ? (
        <div className="remarks good">
          <h3 className="title">{t.because(points(chosen.total))}</h3>
          <ul>
            {chosen.lines.map((line, index) => (
              <li key={line.criterion_id}>
                <Icon name="check" size={18} />
                {`${sheet.criteria[index].name} : ${operation(line) ?? points(line.points)}`}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <Remarks title={texts.tender.toCheck} items={remarks(sheet)} />
      {sheet.locked ? (
        <p className="notice">{t.locked[sheet.locked]}</p>
      ) : editable ? (
        <div className="actions">
          <Button busy={sending} disabled={!complete} onClick={() => void ask()}>
            {t.ask}
          </Button>
          <p className="quiet">{complete ? t.askNote : t.askBlocked}</p>
        </div>
      ) : null}
      {error ? (
        <p className="feedback wrong" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
