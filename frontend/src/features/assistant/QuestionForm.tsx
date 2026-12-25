import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Icon } from "../../design/Icon";
import { Button } from "../../design/ui";
import { texts } from "../../texts";
import { formatCalendarDay } from "../../utils/format";
import type { Answers } from "./procurementState";
import { isoDay } from "./parse";
import { ReuseDialog } from "./ReuseDialog";
import { canReuse, MAX_TEXT, remark, reusedFrom, toFields, type Fields, type Question } from "./questions";

const t = texts.assistant;
const f = t.fields;

type Props<Id extends keyof Fields> = { fields: Fields[Id]; change: (part: Partial<Fields[Id]>) => void };

/** One question: its fields, an immediate word under them, and the way forward. */
export function QuestionForm({
  question,
  answers,
  sessionId,
  typed,
  next,
  editing,
  focus,
  onType,
  onAnswer,
  onSkip,
  onBack,
  onCancel
}: {
  question: Question;
  answers: Answers;
  /** The interview on the server, once it is saved there. */
  sessionId: string | null;
  /** What was typed before the page was closed, if anything. */
  typed: unknown;
  next: string;
  editing: boolean;
  focus: boolean;
  onType: (fields: unknown) => void;
  onAnswer: (fields: Fields[typeof question.id]) => void;
  onSkip: () => void;
  onBack: (() => void) | null;
  onCancel: () => void;
}) {
  const [fields, setFields] = useState(() => (typed as Fields[typeof question.id]) ?? toFields(question, answers));
  const [problem, setProblem] = useState("");
  const [reusing, setReusing] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const [, ask, help] = t.questions[question.id];

  useEffect(() => {
    if (focus) title.current?.focus({ preventScroll: window.innerWidth > 900 });
  }, [focus]);

  function change(part: object) {
    // Once changed by hand, the answer is no longer the one that was approved elsewhere.
    const next = { ...fields, reusedFrom: undefined, ...part };
    setFields(next);
    setProblem("");
    onType(next);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = question.problem(fields, new Date());
    if (!found) {
      onAnswer(fields);
      return;
    }
    setProblem(found);
    form.current?.querySelector<HTMLElement>("input:not([type=radio]), textarea")?.focus();
  }

  const source = reusedFrom(fields);
  const note = source ? t.reuse.from(source) : remark(question, fields, answers);
  return (
    <>
      <form
        ref={form}
        className="question cascade"
        noValidate
        onSubmit={submit}
        onKeyDown={(event) => {
          if (event.key === "Enter" && event.ctrlKey) {
            event.preventDefault();
            form.current?.requestSubmit();
          }
        }}
      >
        <div>
          <h1 className="big" ref={title} tabIndex={-1}>
            {ask}
          </h1>
          <p className="lead">{help}</p>
        </div>
        <div className="answer">
          <Content question={question} fields={fields} change={change} />
        </div>
        <div className="confirm">
          <div className="message">
            <p className={problem ? "feedback wrong" : "feedback"} role={problem ? "alert" : "status"}>
              {problem || note ? <Icon name={problem ? "alert" : "check"} size={18} /> : null}
              {problem || note}
            </p>
            {sessionId && canReuse(question) ? (
              <button type="button" className="link" onClick={() => setReusing(true)}>
                {t.reuse.open}
              </button>
            ) : null}
          </div>
          <div className="forward">
            <Button type="submit" title={t.shortcut}>
              {t.confirm}
            </Button>
            <span className="next">
              {t.after}
              <strong>{next}</strong>
            </span>
            <span className="others">
              {editing ? (
                <button type="button" className="link" onClick={onCancel}>
                  {t.cancel}
                </button>
              ) : onBack ? (
                <button type="button" className="link" onClick={onBack}>
                  {t.previous}
                </button>
              ) : null}
              <button type="button" className="link" onClick={onSkip}>
                {t.unknown}
              </button>
            </span>
          </div>
        </div>
      </form>
      {reusing && sessionId ? (
        <ReuseDialog
          sessionId={sessionId}
          question={question}
          onClose={() => setReusing(false)}
          onTake={(dossier) => {
            setReusing(false);
            change({ ...toFields(question, dossier.answers), reusedFrom: dossier.tender_reference });
          }}
        />
      ) : null}
    </>
  );
}

function Content({ question, fields, change }: { question: Question; fields: unknown; change: (part: object) => void }) {
  switch (question.id) {
    case "object":
      return <ObjectFields fields={fields as Fields["object"]} change={change} />;
    case "scope":
      return <ScopeFields fields={fields as Fields["scope"]} change={change} />;
    case "uses":
      return (
        <Choices fields={fields as Fields["uses"]} change={change} options={t.useChoices} legend={t.questions.uses[1]}>
          <Text
            label={f.constraints}
            hint={f.constraintsHint}
            value={(fields as Fields["uses"]).constraints}
            onChange={(constraints) => change({ constraints })}
          />
        </Choices>
      );
    case "security":
      return (
        <Choices
          fields={fields as Fields["security"]}
          change={change}
          options={t.securityChoices}
          legend={t.questions.security[1]}
        />
      );
    case "budget":
      return <BudgetFields fields={fields as Fields["budget"]} change={change} />;
    case "deadline":
      return <DeadlineFields fields={fields as Fields["deadline"]} change={change} />;
    case "weights":
      return <WeightFields fields={fields as Fields["weights"]} change={change} />;
    default:
      return (
        <Choices fields={fields as Fields["risks"]} change={change} options={t.riskChoices} legend={t.questions.risks[1]} />
      );
  }
}

function ObjectFields({ fields, change }: Props<"object">) {
  const input = useRef<HTMLTextAreaElement>(null);
  return (
    <>
      <label className="field">
        {f.object}
        <textarea
          ref={input}
          rows={2}
          maxLength={MAX_TEXT}
          placeholder={f.objectHint}
          value={fields.object}
          onChange={(event) => change({ object: event.target.value })}
        />
      </label>
      {fields.object ? null : (
        <Ideas
          label={t.ideas}
          ideas={t.objectIdeas}
          onChoose={(object) => {
            change({ object: `${object} ` });
            input.current?.focus();
          }}
        />
      )}
      <Text
        label={f.reason}
        hint={f.reasonHint}
        value={fields.reason}
        onChange={(reason) => change({ reason })}
      />
    </>
  );
}

function ScopeFields({ fields, change }: Props<"scope">) {
  const { sites } = fields;
  const setSite = (index: number, part: Partial<Fields["scope"]["sites"][number]>) =>
    change({ sites: sites.map((site, place) => (place === index ? { ...site, ...part } : site)) });
  const step = (index: number, by: number) =>
    setSite(index, { quantity: String(Math.max(0, (Number(sites[index].quantity.replace(/\s/g, "")) || 0) + by)) });
  return (
    <>
      <div className="kind">
        <Options
          legend={f.kind}
          name="kind"
          options={[
            ["counted", f.counted],
            ["service", f.service]
          ]}
          value={fields.counted ? "counted" : "service"}
          onChange={(kind) => change({ counted: kind === "counted" })}
        />
        {fields.counted ? (
          <Text short label={f.unit} hint={f.unitHint} value={fields.unit} onChange={(unit) => change({ unit })} />
        ) : null}
      </div>
      {fields.counted ? (
        <>
          <ul className="sites">
            {sites.map((site, index) => (
              <li key={index} className="panel">
                <Text
                  short
                  label={f.site}
                  hint={f.siteHint}
                  value={site.name}
                  onChange={(name) => setSite(index, { name })}
                />
                <div className="field">
                  <label htmlFor={`quantity-${index}`}>{f.quantity}</label>
                  <div className="stepper">
                    <button type="button" className="round" aria-label={`${f.quantity} - 1`} onClick={() => step(index, -1)}>
                      <Icon name="minus" />
                    </button>
                    <input
                      id={`quantity-${index}`}
                      inputMode="numeric"
                      autoComplete="off"
                      placeholder="0"
                      value={site.quantity}
                      onChange={(event) => setSite(index, { quantity: event.target.value.replace(/[^\d\s]/g, "").slice(0, 12) })}
                    />
                    <button type="button" className="round" aria-label={`${f.quantity} + 1`} onClick={() => step(index, 1)}>
                      <Icon name="plus" />
                    </button>
                  </div>
                </div>
                {sites.length > 1 ? (
                  <button
                    type="button"
                    className="link"
                    onClick={() => change({ sites: sites.filter((_, place) => place !== index) })}
                  >
                    {f.removeSite(site.name)}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
          <button type="button" className="chip" onClick={() => change({ sites: [...sites, { name: "", quantity: "" }] })}>
            <Icon name="plus" size={18} />
            {f.addSite}
          </button>
        </>
      ) : null}
      <Text
        label={fields.counted ? f.note : f.serviceText}
        hint={fields.counted ? f.noteHint : f.serviceHint}
        value={fields.note}
        onChange={(note) => change({ note })}
      />
    </>
  );
}

function BudgetFields({ fields, change }: Props<"budget">) {
  return (
    <>
      <div className="pair">
        <Text short label={f.amount} hint={f.amountHint} value={fields.amount} onChange={(amount) => change({ amount })} />
        <Text short label={f.warranty} hint={f.warrantyHint} value={fields.warranty} onChange={(warranty) => change({ warranty })} />
      </div>
      <Options
        legend={f.tax}
        name="tax"
        options={[
          ["HT", f.ht],
          ["TTC", f.ttc]
        ]}
        value={fields.tax}
        onChange={(tax) => change({ tax: tax as "HT" | "TTC" })}
      />
      <div className="pair">
        <Text label={f.support} hint={f.supportHint} value={fields.support} onChange={(support) => change({ support })} />
        <Text label={f.conditions} hint={f.conditionsHint} value={fields.note} onChange={(note) => change({ note })} />
      </div>
    </>
  );
}

function DeadlineFields({ fields, change }: Props<"deadline">) {
  return (
    <>
      <div className="pair">
        <Text short label={f.when} hint={f.whenHint} value={fields.when} onChange={(when) => change({ when })} />
        <label className="field">
          {f.calendar}
          <input
            type="date"
            min={isoDay(new Date())}
            value={/^\d{4}-\d{2}-\d{2}$/.test(fields.when) ? fields.when : ""}
            onChange={(event) => event.target.value && change({ when: formatCalendarDay(event.target.value) })}
          />
        </label>
      </div>
      {fields.when ? null : <Ideas label={t.ideas} ideas={f.whenIdeas} onChoose={(when) => change({ when })} />}
      <Text label={f.deadlineNote} value={fields.note} onChange={(note) => change({ note })} />
    </>
  );
}

function WeightFields({ fields, change }: Props<"weights">) {
  const { criteria } = fields;
  const set = (index: number, part: Partial<Fields["weights"]["criteria"][number]>) =>
    change({ criteria: criteria.map((item, place) => (place === index ? { ...item, ...part } : item)) });
  return (
    <>
      <ul className="panel weights">
        {criteria.map((item, index) => (
          <li key={index}>
            {index < t.criteria.length ? (
              <span id={`criterion-${index}`}>{item.name}</span>
            ) : (
              <input
                aria-label={f.criterion}
                placeholder={f.criterion}
                maxLength={60}
                value={item.name}
                onChange={(event) => set(index, { name: event.target.value })}
              />
            )}
            <input
              type="range"
              min={0}
              max={100}
              step={5}
              aria-label={f.weight(item.name)}
              value={item.weight}
              onChange={(event) => set(index, { weight: Number(event.target.value) })}
            />
            <output>{item.weight}</output>
            {index < t.criteria.length ? null : (
              <button
                type="button"
                className="round"
                aria-label={f.removeCriterion(item.name)}
                onClick={() => change({ criteria: criteria.filter((_, place) => place !== index) })}
              >
                <Icon name="cross" />
              </button>
            )}
          </li>
        ))}
      </ul>
      <button type="button" className="chip" onClick={() => change({ criteria: [...criteria, { name: "", weight: 0 }] })}>
        <Icon name="plus" size={18} />
        {f.addCriterion}
      </button>
      <Text label={f.eliminatory} hint={f.eliminatoryHint} value={fields.note} onChange={(note) => change({ note })} />
    </>
  );
}

function Choices({
  fields,
  change,
  options,
  legend,
  children
}: {
  fields: { choices: string[]; other: string };
  change: (part: object) => void;
  options: string[];
  legend: string;
  /** Another field, beside the free one. */
  children?: ReactNode;
}) {
  return (
    <>
      <fieldset>
        <legend className="sr">{legend}</legend>
        <div className="cards">
          {options.map((option) => (
            <label key={option} className="card">
              <input
                type="checkbox"
                checked={fields.choices.includes(option)}
                onChange={(event) =>
                  change({
                    choices: options.filter((item) => (item === option ? event.target.checked : fields.choices.includes(item)))
                  })
                }
              />
              <span>{option}</span>
              <Icon name="check" className="tick" />
            </label>
          ))}
        </div>
      </fieldset>
      <div className="pair">
        <Text label={f.other} value={fields.other} onChange={(other) => change({ other })} />
        {children}
      </div>
    </>
  );
}

function Options({
  legend,
  name,
  options,
  value,
  onChange
}: {
  legend: string;
  name: string;
  options: Array<[value: string, label: string]>;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <fieldset className="options">
      <legend className="sr">{legend}</legend>
      {options.map(([option, label]) => (
        <label key={option}>
          <input type="radio" name={name} checked={value === option} onChange={() => onChange(option)} />
          <span>{label}</span>
        </label>
      ))}
    </fieldset>
  );
}

function Text({
  label,
  hint,
  value,
  short = false,
  onChange
}: {
  label: string;
  hint?: string;
  value: string;
  short?: boolean;
  onChange: (value: string) => void;
}): ReactNode {
  const shared = { value, placeholder: hint };
  return (
    <label className="field">
      {label}
      {short ? (
        <input {...shared} maxLength={120} autoComplete="off" onChange={(event) => onChange(event.target.value)} />
      ) : (
        <textarea {...shared} rows={2} maxLength={MAX_TEXT} onChange={(event) => onChange(event.target.value)} />
      )}
    </label>
  );
}

function Ideas({ label, ideas, onChoose }: { label: string; ideas: string[]; onChoose: (idea: string) => void }) {
  return (
    <div className="ideas" role="group" aria-label={label}>
      {ideas.map((idea) => (
        <button key={idea} type="button" className="chip" onClick={() => onChoose(idea)}>
          {idea}
        </button>
      ))}
    </div>
  );
}
