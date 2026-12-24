import type { AISpecificationRun } from "../../../types/api";
import type { DocumentBlock, DocumentPassage, SpecificationDocument } from "./documentTypes";
import { exportFilename, saveBlob } from "./exportUtils";
import { buildSpecificationDocument } from "./specificationDocument";

type DocxModule = typeof import("docx");

export async function downloadSpecificationDocx(run: AISpecificationRun) {
  saveBlob(await renderSpecificationDocx(run), exportFilename(run, "docx"));
}

export async function renderSpecificationDocx(run: AISpecificationRun): Promise<Blob> {
  const docx = await import("docx");
  return docx.Packer.toBlob(buildDocxDocument(buildSpecificationDocument(run), docx));
}

function buildDocxDocument(model: SpecificationDocument, docx: DocxModule) {
  const { AlignmentType, Document, Footer, Header, PageNumber, Paragraph, TextRun } = docx;

  return new Document({
    title: model.title,
    styles: {
      default: {
        document: {
          run: { font: "Aptos", size: 22, color: "172033" },
          paragraph: { spacing: { line: 290, after: 140 } }
        }
      },
      paragraphStyles: [
        {
          id: "Title",
          name: "Title",
          basedOn: "Normal",
          next: "Normal",
          run: { size: 42, bold: true, color: "10253F", font: "Aptos Display" },
          paragraph: { spacing: { after: 240 } }
        },
        {
          id: "Heading1",
          name: "Heading 1",
          basedOn: "Normal",
          next: "Normal",
          run: { size: 28, bold: true, color: "10253F", font: "Aptos Display" },
          paragraph: { spacing: { before: 280, after: 140 } }
        }
      ]
    },
    sections: [
      {
        properties: {
          page: {
            margin: { top: 1040, right: 900, bottom: 900, left: 900 }
          }
        },
        headers: {
          default: new Header({
            children: [
              new Paragraph({
                alignment: AlignmentType.RIGHT,
                children: [new TextRun({ text: model.reference, color: "66758A" })]
              })
            ]
          })
        },
        footers: {
          default: new Footer({
            children: [
              new Paragraph({
                alignment: AlignmentType.CENTER,
                children: [
                  new TextRun({ text: "Cahier des charges - Page ", color: "66758A" }),
                  new TextRun({ children: [PageNumber.CURRENT], color: "66758A" }),
                  new TextRun({ text: " / ", color: "66758A" }),
                  new TextRun({ children: [PageNumber.TOTAL_PAGES], color: "66758A" })
                ]
              })
            ]
          })
        },
        children: [
          ...coverPage(model, docx),
          ...model.sections.flatMap((section) => [
            heading(section.title, docx),
            ...section.passages.flatMap((passage) => renderPassage(passage, docx))
          ])
        ]
      }
    ]
  });
}

function coverPage(model: SpecificationDocument, docx: DocxModule) {
  const { HeadingLevel, Paragraph, PageBreak, TextRun } = docx;
  return [
    new Paragraph({
      children: [new TextRun({ text: "CAHIER DES CHARGES", bold: true, color: "176B5C", size: 24 })],
      spacing: { before: 500, after: 420 }
    }),
    new Paragraph({
      heading: HeadingLevel.TITLE,
      children: [new TextRun({ text: model.title, bold: true, color: "10253F", size: 40 })]
    }),
    documentTable(null, model.details.map((row) => [row.label, row.value]), docx),
    new Paragraph({ children: [new PageBreak()] })
  ];
}

function renderPassage(passage: DocumentPassage, docx: DocxModule) {
  return [
    ...(passage.note ? [note(passage.note, docx)] : []),
    ...passage.blocks.flatMap((block) => renderBlock(block, docx))
  ];
}

function renderBlock(block: DocumentBlock, docx: DocxModule) {
  switch (block.kind) {
    case "paragraph":
      return [paragraph(block.text, docx)];
    case "bullets":
      return block.items.map((item) => bullet(item, docx));
    case "table":
      // Word joins two tables that no paragraph separates.
      return [documentTable(block.columns, block.rows, docx), new docx.Paragraph({ text: "" })];
  }
}

function heading(text: string, docx: DocxModule) {
  const { BorderStyle, HeadingLevel, Paragraph, TextRun } = docx;
  return new Paragraph({
    heading: HeadingLevel.HEADING_1,
    keepNext: true,
    children: [new TextRun({ text, bold: true, color: "10253F" })],
    border: { bottom: { color: "DCE5EF", size: 8, space: 2, style: BorderStyle.SINGLE } }
  });
}

function paragraph(text: string, docx: DocxModule) {
  const { Paragraph, TextRun } = docx;
  return new Paragraph({
    children: [new TextRun({ text })],
    spacing: { after: 160 }
  });
}

function bullet(text: string, docx: DocxModule) {
  const { Paragraph, TextRun } = docx;
  return new Paragraph({
    bullet: { level: 0 },
    children: [new TextRun({ text })],
    spacing: { after: 80 }
  });
}

function note(text: string, docx: DocxModule) {
  const { Paragraph, TextRun } = docx;
  return new Paragraph({
    keepNext: true,
    children: [new TextRun({ text, bold: true, italics: true, color: "8A5A00" })],
    spacing: { before: 120, after: 60 }
  });
}

function documentTable(columns: string[] | null, rows: string[][], docx: DocxModule) {
  const { BorderStyle, Table, TableRow, WidthType } = docx;
  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    borders: tableBorders(BorderStyle, "DCE5EF"),
    rows: [
      ...(columns
        ? [
            new TableRow({
              tableHeader: true,
              children: columns.map((column) => cell(column, docx, { header: true }))
            })
          ]
        : []),
      ...rows.map(
        (row) =>
          new TableRow({
            children: row.map((value, index) => cell(value, docx, { label: index === 0 }))
          })
      )
    ]
  });
}

function cell(
  text: string,
  docx: DocxModule,
  options: { header?: boolean; label?: boolean } = {}
) {
  const { Paragraph, ShadingType, TableCell, TextRun } = docx;
  return new TableCell({
    shading: options.header
      ? { type: ShadingType.CLEAR, fill: "10253F" }
      : options.label
        ? { type: ShadingType.CLEAR, fill: "F5F7FA" }
        : undefined,
    margins: { top: 120, bottom: 120, left: 120, right: 120 },
    children: [
      new Paragraph({
        children: [
          new TextRun({
            text,
            bold: Boolean(options.header || options.label),
            color: options.header ? "FFFFFF" : "172033"
          })
        ]
      })
    ]
  });
}

function tableBorders(BorderStyle: DocxModule["BorderStyle"], color: string) {
  return {
    top: { style: BorderStyle.SINGLE, size: 1, color },
    bottom: { style: BorderStyle.SINGLE, size: 1, color },
    left: { style: BorderStyle.SINGLE, size: 1, color },
    right: { style: BorderStyle.SINGLE, size: 1, color },
    insideHorizontal: { style: BorderStyle.SINGLE, size: 1, color },
    insideVertical: { style: BorderStyle.SINGLE, size: 1, color }
  };
}
