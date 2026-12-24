import type { DocumentBlock } from "./documentTypes";

/** Show a passage on screen with the paragraphs, lists and tables written in the files. */
export function DocumentBlocks({ blocks }: { blocks: DocumentBlock[] }) {
  return (
    <>
      {blocks.map((block, index) => (
        <Block key={index} block={block} />
      ))}
    </>
  );
}

function Block({ block }: { block: DocumentBlock }) {
  if (block.kind === "paragraph") return <p>{block.text}</p>;
  if (block.kind === "bullets") {
    return (
      <ul>
        {block.items.map((item, index) => (
          <li key={index}>{item}</li>
        ))}
      </ul>
    );
  }
  return (
    <div className="specification-table">
      <table>
        <thead>
          <tr>
            {block.columns.map((column, index) => (
              <th key={index}>{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {block.rows.map((row, index) => (
            <tr key={index}>
              {row.map((cell, column) => (
                <td key={column}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
