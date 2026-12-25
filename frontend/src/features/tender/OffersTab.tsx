import { useState, type FormEvent } from "react";
import { evaApi } from "../../api/client";
import { useAuth, usePermission } from "../../auth/AuthContext";
import { Icon } from "../../design/Icon";
import { showMessage } from "../../design/toastStore";
import { Blank, Button } from "../../design/ui";
import { durationText, fieldName, serverTexts } from "../../serverTexts";
import { texts } from "../../texts";
import type { GmailSupplierResponseExtraction } from "../../types/api";
import { errorText, formatMoney } from "../../utils/format";
import { Remarks } from "./Remarks";
import type { TenderData } from "./tenderData";

const t = texts.tender;

export function OffersTab({ data, reference, onLinked }: { data: TenderData; reference: string; onLinked: () => Promise<void> }) {
  if (!data.responses.length) {
    return <Blank title={t.noOffers}>{data.dossier?.offer_count ? t.noOfferDetails : t.noOffersDetail}</Blank>;
  }
  return (
    <ul className="offers">
      {data.responses.map((response) => (
        <Offer
          key={response.response_id}
          response={response}
          references={[...new Set([reference, ...data.references])]}
          reference={reference}
          onLinked={onLinked}
        />
      ))}
    </ul>
  );
}

function Offer({
  response,
  references,
  reference,
  onLinked
}: {
  response: GmailSupplierResponseExtraction;
  references: string[];
  reference: string;
  onLinked: () => Promise<void>;
}) {
  const canLink = usePermission("supplier.assign");
  const [linking, setLinking] = useState(false);
  const values = new Map(response.extracted_fields.map((field) => [field.field, field.value]));
  const read = (field: string) => {
    const value = values.get(field);
    if (value === null || value === undefined || value === "") return null;
    // A delay is read as a number and its unit.
    const { value: amount, unit } = value as { value?: unknown; unit?: unknown };
    return typeof amount === "number" && typeof unit === "string" ? `${amount} ${unit.replace("_", " ")}` : String(value);
  };
  const price = values.get("total_price");
  const toLink = response.requires_human_tender_assignment || response.tender_resolution_status !== "resolved";
  const facts: Array<[string, string | null]> = [
    [t.offer.price, typeof price === "number" ? formatMoney(price, read("currency")) : read("total_price")],
    [t.offer.delivery, read("delivery_lead_time")],
    [t.offer.warranty, read("warranty")],
    [t.offer.payment, read("payment_terms")],
    [t.offer.validity, read("offer_validity")],
    [t.offer.quotation, read("quotation_reference")]
  ];
  const remarks = serverTexts([...response.warnings, ...response.tender_resolution_warnings]);
  if (response.missing_fields.length) remarks.push(t.missingFields(response.missing_fields.map(fieldName).join(", ")));
  const name = read("supplier_name") ?? read("supplier_email") ?? t.unnamed;
  return (
    <li className="panel">
      <header>
        <div>
          <h2 className="title">{name}</h2>
          {read("supplier_email") && read("supplier_email") !== name ? <p className="quiet">{read("supplier_email")}</p> : null}
        </div>
        {toLink ? (
          <span className="tag late">
            <Icon name="alert" size={16} />
            {t.toLink}
          </span>
        ) : (
          <span className="tag good">
            <Icon name="check" size={16} />
            {t.linked}
          </span>
        )}
      </header>
      <dl className="values">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className={value ? undefined : "quiet"}>{value ? durationText(value) : texts.common.notProvided}</dd>
          </div>
        ))}
      </dl>
      {response.sources.length ? (
        <p className="files">
          <span className="quiet">{t.offer.files} : </span>
          {response.sources
            .map((source) => {
              const unread = source.extraction_status === "failed" || source.extraction_status === "unsupported";
              return `${source.filename ?? t.message}${unread ? ` (${t.unread})` : ""}`;
            })
            .join(", ")}
        </p>
      ) : null}
      <Remarks items={remarks} />
      {toLink ? (
        linking ? (
          <LinkForm
            responseId={response.response_id}
            references={references}
            reference={reference}
            onCancel={() => setLinking(false)}
            onLinked={onLinked}
          />
        ) : canLink ? (
          <div className="actions">
            <button type="button" className="chip" onClick={() => setLinking(true)}>
              {t.link}
            </button>
            <p className="quiet">{t.linkWarning}</p>
          </div>
        ) : (
          <p className="quiet">{t.linkForbidden}</p>
        )
      ) : null}
    </li>
  );
}

function LinkForm({
  responseId,
  references,
  reference,
  onCancel,
  onLinked
}: {
  responseId: string;
  references: string[];
  reference: string;
  onCancel: () => void;
  onLinked: () => Promise<void>;
}) {
  const user = useAuth();
  const [chosen, setChosen] = useState(reference);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await evaApi.assignGmailSupplierResponseToTender(responseId, {
        tender_reference: chosen,
        // Ignored by the server, which records the signed-in person.
        assigned_by: user.email ?? user.user_id,
        reason: reason.trim() || undefined
      });
      showMessage(t.linkedDone);
      await onLinked();
      onCancel();
    } catch (problem) {
      setError(errorText(problem));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="form" onSubmit={(event) => void submit(event)}>
      <label className="field">
        {t.linkTo}
        <select value={chosen} onChange={(event) => setChosen(event.target.value)}>
          {references.map((item) => (
            <option key={item}>{item}</option>
          ))}
        </select>
      </label>
      <label className="field">
        {t.linkReason}
        <input value={reason} maxLength={500} onChange={(event) => setReason(event.target.value)} />
      </label>
      <p className="quiet">{t.linkBy(user.display_name)}</p>
      {error ? (
        <p className="feedback wrong" role="alert">
          {error}
        </p>
      ) : null}
      <div className="actions">
        <Button small type="submit" icon="check" busy={saving}>
          {t.linkConfirm}
        </Button>
        <button type="button" className="link" onClick={onCancel}>
          {t.cancel}
        </button>
      </div>
    </form>
  );
}
