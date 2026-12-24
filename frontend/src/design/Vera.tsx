import { useId, type ReactNode } from "react";
import { usePageTitle } from "./headerSlot";

/** Each mood follows something real: a request, a success, a wait. */
export type Mood = "rest" | "listen" | "think" | "smile";

/** The face of the assistant. The dots around it count what is done. */
export function Vera({ mood = "rest", dots = [] }: { mood?: Mood; dots?: boolean[] }) {
  const id = useId();
  return (
    <div className="vera" data-mood={mood} aria-hidden="true">
      <svg viewBox="0 0 160 160">
        <defs>
          <radialGradient id={`${id}sun`} cx=".35" cy=".3" r=".85">
            <stop offset="0" stopColor="#9B7BE8" />
            <stop offset="1" stopColor="#5B3FD1" />
          </radialGradient>
          <radialGradient id={`${id}moon`} cx=".35" cy=".3" r=".9">
            <stop offset="0" stopColor="#E8F6FF" />
            <stop offset="1" stopColor="#C9B3FF" />
          </radialGradient>
          <radialGradient id={`${id}gold`}>
            <stop offset=".6" stopColor="#FFC94D" stopOpacity=".75" />
            <stop offset="1" stopColor="#FFC94D" stopOpacity="0" />
          </radialGradient>
        </defs>
        <g className="orbit">
          {dots.map((lit, index) => {
            const angle = ((index * 360) / dots.length - 90) * (Math.PI / 180);
            return (
              <circle
                key={index}
                className={lit ? "lit" : undefined}
                cx={80 + 75 * Math.cos(angle)}
                cy={80 + 75 * Math.sin(angle)}
                r={lit ? 5 : 3}
              />
            );
          })}
        </g>
        <circle className="wave" cx="80" cy="80" r="46" />
        <g className="breath">
          <circle className="gilding" cx="80" cy="80" r="64" fill={`url(#${id}gold)`} />
          <circle className="halo" cx="80" cy="80" r="60" />
          <g className="rays">
            {Array.from({ length: 12 }, (_, index) => (
              <path key={index} d={`M80 ${index % 2 ? 25 : 21}V30`} transform={`rotate(${index * 30 + 15} 80 80)`} />
            ))}
          </g>
          <circle className="sun" cx="80" cy="80" r="42" fill={`url(#${id}sun)`} />
          <g className="moon">
            <circle cx="80" cy="80" r="46" fill={`url(#${id}moon)`} />
            <g fill="#9B7BE8" opacity=".42">
              <circle cx="50" cy="96" r="6" />
              <circle cx="104" cy="52" r="7" />
              <circle cx="112" cy="92" r="4" />
              <circle cx="66" cy="48" r="3.5" />
            </g>
          </g>
          <g className="eyes">
            <ellipse cx="66" cy="74" rx="4.6" ry="6.4" />
            <ellipse cx="94" cy="74" rx="4.6" ry="6.4" />
          </g>
          <g className="strokes">
            <path className="joy" d="M59 76q7-9 14 0M87 76q7-9 14 0" />
            <path className="calm" d="M70 91q10 8 20 0" />
            <path className="pout" d="M75 93h10" />
            <path className="laugh" d="M64 89l12 11 22-19" />
          </g>
        </g>
      </svg>
    </div>
  );
}

/** VERA and her sentence, at the top of a screen. */
export function VeraSays({ mood, dots, children }: { mood?: Mood; dots?: boolean[]; children: string }) {
  return (
    <div className="says">
      <Vera mood={mood} dots={dots} />
      <Sentence>{children}</Sentence>
    </div>
  );
}

function Sentence({ children }: { children: string }) {
  return (
    <p aria-live="polite">
      <span key={children}>{children}</span>
    </p>
  );
}

/** Head of a management page: a small VERA, the title, one sentence, one action. */
export function PageHead({
  title,
  mood,
  dots,
  sentence,
  children
}: {
  title: string;
  mood?: Mood;
  dots?: boolean[];
  sentence: string;
  children?: ReactNode;
}) {
  usePageTitle(title);
  return (
    <header className="page-head">
      <Vera mood={mood} dots={dots} />
      <div>
        <h1>{title}</h1>
        <Sentence>{sentence}</Sentence>
      </div>
      {children ? <div className="actions">{children}</div> : null}
    </header>
  );
}
