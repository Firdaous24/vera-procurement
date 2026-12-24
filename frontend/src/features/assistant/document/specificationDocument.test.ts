// @vitest-environment node
import { describe, expect, it } from "vitest";
import { specificationFixture, specificationRunFixture } from "../../../test/mockApi";
import type { AISpecificationParagraph, AISpecificationRun } from "../../../types/api";
import { buildSpecificationDocument, renderSpecificationDocx, renderSpecificationPdf, textBlocks } from "./index";

const UNIQUE = "Phrase témoin n° 7431 : le cœur du système coûte 12 500 €, été compris.";

function runWith(
  paragraphs: Array<Partial<AISpecificationParagraph>>,
  changes: Partial<AISpecificationRun> = {}
): AISpecificationRun {
  const section = specificationFixture.sections[0];
  return {
    ...specificationRunFixture,
    ...changes,
    specification: {
      ...specificationFixture,
      sections: [
        {
          ...section,
          paragraphs: paragraphs.map((paragraph, index) => ({
            ...section.paragraphs[0],
            paragraph_id: `P${index}`,
            ...paragraph
          }))
        },
        { ...section, section_id: "EMPTY", title: "Section vide", paragraphs: [] }
      ]
    }
  };
}

/** Every text of the document, in order: exactly what the screen shows. */
function expectedTexts(run: AISpecificationRun): string[] {
  const model = buildSpecificationDocument(run);
  return [
    "CAHIER DES CHARGES",
    model.title,
    ...model.details.flatMap((row) => [row.label, row.value]),
    ...model.sections.flatMap((section) => [
      section.title,
      ...section.passages.flatMap((passage) => [
        ...(passage.note ? [passage.note] : []),
        ...passage.blocks.flatMap((block) =>
          block.kind === "paragraph" ? [block.text] : block.kind === "bullets" ? block.items : [block.columns, ...block.rows].flat()
        )
      ])
    ])
  ];
}

async function docxTexts(run: AISpecificationRun): Promise<string[]> {
  const { default: JSZip } = await import("jszip");
  const zip = await JSZip.loadAsync(await (await renderSpecificationDocx(run)).arrayBuffer());
  const xml = await zip.file("word/document.xml")!.async("string");
  return [...xml.matchAll(/<w:p[ >].*?<\/w:p>/gs)]
    .map(([paragraph]) =>
      [...paragraph.matchAll(/<w:t(?: [^>]*)?>(.*?)<\/w:t>/gs)]
        .map((match) => match[1])
        .join("")
        .replace(/&lt;/g, "<")
        .replace(/&gt;/g, ">")
        .replace(/&quot;/g, '"')
        .replace(/&apos;/g, "'")
        .replace(/&amp;/g, "&")
    )
    .filter(Boolean);
}

/** The text drawn in the PDF, without the page headers and footers. */
async function pdfTexts(run: AISpecificationRun): Promise<string> {
  const bytes = Buffer.from(await (await renderSpecificationPdf(run)).arrayBuffer()).toString("latin1");
  const decoder = new TextDecoder("windows-1252");
  return [...bytes.matchAll(/\(((?:\\.|[^\\)])*)\) Tj/gs)]
    .map((match) =>
      decoder.decode(Buffer.from(match[1].replace(/\\([()\\])/g, "$1").replace(/\\r/g, "\r"), "latin1"))
    )
    .filter((text) => text !== "•" && !/^Page \d+ \/ \d+$/.test(text))
    .join(" ");
}

const words = (text: string) => text.split(/[\s\u00a0]+/).filter(Boolean);

describe("specification files", () => {
  it("write exactly the text shown on screen, with accents and tables, and nothing else", async () => {
    const run = runWith([
      { text: UNIQUE },
      { text: "Le titulaire fournit :\n- des écrans ;\n- des câbles (3 m).\n\n| Lot | Quantité |\n| --- | --- |\n| Écrans | 25 |\n| Câbles | 50 |" },
      { text: "Réponse copiée", origin: "answers", needs_review: true },
      { text: "À préciser", origin: "missing", needs_review: true }
    ]);
    const expected = expectedTexts(run);

    expect(expected).toContain(UNIQUE);
    expect(await docxTexts(run)).toEqual(expected);
    // The cover title is drawn before its label; the order of the rest is unchanged.
    const pdf = words((await pdfTexts(run)).replace(new RegExp(`${run.tender_reference} (?=$)`), ""));
    const wanted = words(expected.join(" "));
    const count = (list: string[], word: string) => list.filter((item) => item === word).length;
    const extra = pdf.filter((word) => count(pdf, word) > count(wanted, word));
    // Only the page header is added: the reference of the tender.
    expect([...new Set(extra)]).toEqual([run.tender_reference]);
    expect(wanted.filter((word) => count(wanted, word) > count(pdf, word))).toEqual([]);
    expect(pdf.join(" ")).toContain(words(UNIQUE).join(" "));
  });

  it("give the reference, the version and the status of an older version", async () => {
    const run = runWith([{ text: "Ancien texte." }], { version_number: 3, status: "superseded" });
    const texts = await docxTexts(run);

    expect(texts).toEqual(expect.arrayContaining(["AO-2026-001", "3", "Version remplacée, non approuvée", "Ancien texte."]));
    expect(await pdfTexts(run)).toContain("Ancien texte.");
    expect(texts).not.toContain("2. Section vide");
  });

  it("say that the approver was not recorded for an approved version", () => {
    const run = runWith([{ text: "Texte." }], { status: "approved" });
    const document = buildSpecificationDocument(run);

    expect(document.details).toContainEqual({ label: "Approbateur", value: "Non enregistré" });
    const known = { ...run, approved_by_name: "Nadia", approved_at: "2026-08-02T10:00:00+00:00" };
    expect(buildSpecificationDocument(known).details).toContainEqual({
      label: "Approbateur",
      value: "Nadia, le 2 août 2026"
    });
  });

  it("keep every word of a long document and of a table row taller than a page", async () => {
    const long = Array.from({ length: 900 }, (_, index) => `mot${index}`);
    const run = runWith([{ text: long.join(" ") }, { text: `| A | B |\n|---|---|\n| x | ${long.map((word) => `c${word}`).join(" ")} |` }]);
    const text = new Set(words(await pdfTexts(run)));

    expect(long.filter((word) => !text.has(word) || !text.has(`c${word}`))).toEqual([]);
  });

  it("refuse a PDF that would lose a character", async () => {
    const run = runWith([{ text: "Le mot عقد doit rester lisible." }]);

    await expect(renderSpecificationPdf(run)).rejects.toThrow(/Download the Word file/);
    expect(await docxTexts(run)).toContain("Le mot عقد doit rester lisible.");
  });
});

describe("textBlocks", () => {
  it("keeps the cells of irregular tables and lines that only look like a table", () => {
    expect(textBlocks("| A | B |\n|---|---|\n| 1 | 2 | 3 |")).toEqual([
      { kind: "table", columns: ["A", "B", ""], rows: [["1", "2", "3"]] }
    ]);
    expect(textBlocks("| seul |")).toEqual([{ kind: "paragraph", text: "| seul |" }]);
  });

  it("removes Markdown marks and control characters, not text", () => {
    expect(textBlocks("## Titre\n**Gras** et 2 * 3\u0000\n1. Premier")).toEqual([
      { kind: "paragraph", text: "Titre" },
      { kind: "paragraph", text: "Gras et 2 * 3" },
      { kind: "paragraph", text: "1. Premier" }
    ]);
  });
});
