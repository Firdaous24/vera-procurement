import { formatMoment } from "../../utils/format";
import type { HistoryItem } from "./history";
import "./timeline.css";

/** What happened, the latest first. */
export function Timeline({ items }: { items: HistoryItem[] }) {
  // The server sends each history from its beginning: at the same time, the later line wins.
  const sorted = [...items].reverse().sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());
  return (
    <ol className="timeline">
      {sorted.map((item) => (
        <li key={item.id}>
          <strong>{item.label}</strong>
          {item.subject ? <span>{item.subject}</span> : null}
          <span className="quiet">
            {item.who}, <time dateTime={item.at}>{formatMoment(item.at)}</time>
          </span>
          {item.note ? <q>{item.note}</q> : null}
        </li>
      ))}
    </ol>
  );
}
