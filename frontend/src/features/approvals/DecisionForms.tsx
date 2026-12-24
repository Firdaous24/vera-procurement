import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError, evaApi } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { Icon, type IconName } from "../../design/Icon";
import { Button } from "../../design/ui";
import { errorText } from "../../utils/format";
import { texts } from "../../texts";
import type { Approval, AwardStatus, ValidationDecisionRequest } from "../../types/api";

const t = texts.approvals;

const icons: Record<keyof typeof t.choices, IconName> = { approved: "check", changes_requested: "pen", rejected: "cross" };

type FormProps = {
  approval: Approval;
  /** Called once the server confirmed the decision. */
  onRecorded: (message: string) => Promise<void>;
  /** Called when the server says somebody else decided meanwhile. */
  onRefused: (reason: string) => Promise<void>;
};

/** Approve, ask for changes or refuse. Nothing is chosen in advance. */
export function DecisionForm({ approval, onRecorded, onRefused }: FormProps) {
  const [choice, setChoice] = useState<ValidationDecisionRequest["status"] | null>(null);
  const [comments, setComments] = useState("");
  const { saving, error, send } = useSend(onRefused);
  const needsReason = choice === "rejected" || choice === "changes_requested";

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!choice) return;
    void send(async () => {
      await evaApi.updateValidationDecision(approval.validation_id, { status: choice, comments: comments.trim() });
      await onRecorded(t.recorded);
    });
  }

  return (
    <form className="form decision" onSubmit={submit}>
      <fieldset>
        <legend className="title">{t.decision}</legend>
        <div className="cards">
          {(Object.keys(t.choices) as Array<keyof typeof t.choices>).map((status) => (
            <label key={status} className="card">
              <input type="radio" name="decision" checked={choice === status} onChange={() => setChoice(status)} />
              <Icon name={icons[status]} />
              <span>{t.choices[status]}</span>
            </label>
          ))}
        </div>
      </fieldset>
      {choice ? <Comment required={needsReason} value={comments} onChange={setComments} /> : null}
      <Signature />
      {error ? (
        <p className="feedback wrong" role="alert">
          {error}
        </p>
      ) : null}
      <Button type="submit" icon="check" busy={saving} disabled={!choice || (needsReason && !comments.trim())}>
        {saving ? t.saving : t.submit}
      </Button>
    </form>
  );
}

/** Record the final decision that follows an approved supplier choice. */
export function AwardForm({ approval, onRecorded, onRefused }: FormProps) {
  const [status, setStatus] = useState<AwardStatus | null>(null);
  const [supplier, setSupplier] = useState("");
  const [comments, setComments] = useState("");
  const { saving, error, send } = useSend(onRefused);
  const needsSupplier = status === "awarded" || status === "negotiation_required";
  const offers = approval.offers.filter((offer) => offer.supplier_name && offer.supplier_email);
  const chosen = needsSupplier ? offers[Number(supplier || NaN)] : undefined;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!status) return;
    void send(async () => {
      await evaApi.recordAward({
        validation_id: approval.validation_id,
        pipeline_run_id: approval.pipeline_run_id,
        tender_reference: approval.tender_reference,
        decision_status: status,
        selected_supplier_name: chosen?.supplier_name ?? null,
        selected_supplier_email: chosen?.supplier_email ?? null,
        comments: comments.trim()
      });
      await onRecorded(t.awardRecorded);
    });
  }

  return (
    <form className="form decision" onSubmit={submit}>
      <p>{t.awardIntro}</p>
      <fieldset>
        <legend className="title">{t.awardTitle}</legend>
        <div className="cards">
          {(Object.keys(t.awards) as AwardStatus[]).map((item) => (
            <label key={item} className="card">
              <input type="radio" name="award" checked={status === item} onChange={() => setStatus(item)} />
              <span>{t.awards[item]}</span>
              <span className="tick">
                <Icon name="check" size={18} />
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {needsSupplier ? (
        <label className="field">
          {t.supplier}
          <select value={supplier} onChange={(event) => setSupplier(event.target.value)}>
            <option value="">{t.chooseSupplier}</option>
            {offers.map((offer, index) => (
              <option key={index} value={index}>
                {offer.supplier_name}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      {status ? <Comment required={false} value={comments} onChange={setComments} /> : null}
      <Signature />
      {error ? (
        <p className="feedback wrong" role="alert">
          {error}
        </p>
      ) : null}
      <Button type="submit" icon="check" busy={saving} disabled={!status || (needsSupplier && !chosen)}>
        {saving ? t.saving : t.awardSubmit}
      </Button>
    </form>
  );
}

function useSend(onRefused: (reason: string) => Promise<void>) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function send(action: () => Promise<void>) {
    setSaving(true);
    setError("");
    try {
      await action();
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409) await onRefused(reason.message);
      else setError(errorText(reason));
    } finally {
      setSaving(false);
    }
  }
  return { saving, error, send };
}

function Comment({
  required,
  value,
  onChange
}: {
  required: boolean;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="field">
      {required ? t.reason : t.comment}
      <textarea rows={4} maxLength={5000} required={required} value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

function Signature() {
  return <p className="quiet">{t.signature(useAuth().display_name)}</p>;
}
