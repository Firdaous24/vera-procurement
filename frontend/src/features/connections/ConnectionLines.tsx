import { Icon } from "../../design/Icon";
import { texts } from "../../texts";
import type { ConnectionState } from "../../types/api";

const t = texts.connections;
const troubled = ["interrupted", "not_configured", "not_connected", "simulated"];

export function ConnectionTag({ state }: { state: ConnectionState["state"] }) {
  return (
    <span className={state === "interrupted" ? "tag late" : troubled.includes(state) ? "tag" : "tag good"}>
      <Icon name={troubled.includes(state) ? "alert" : "check"} size={16} />
      {t.states[state]}
    </span>
  );
}

/** One line per outside service, with its real state. */
export function ConnectionLines({ connections }: { connections: ConnectionState[] }) {
  return (
    <ul className="lines">
      {connections.map((item) => (
        <li key={item.service}>
          {t.services[item.service]}
          <ConnectionTag state={item.state} />
        </li>
      ))}
    </ul>
  );
}
