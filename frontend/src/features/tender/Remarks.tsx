import { Icon } from "../../design/Icon";

/** A list of remarks, or nothing. */
export function Remarks({ items, title }: { items: string[]; title?: string }) {
  if (!items.length) return null;
  return (
    <div className="remarks">
      {title ? <h3 className="title">{title}</h3> : null}
      <ul>
        {items.map((item) => (
          <li key={item}>
            <Icon name="alert" size={18} />
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}
