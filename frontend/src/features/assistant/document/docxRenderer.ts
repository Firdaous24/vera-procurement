import {
  buildInternalTraceabilityRecord,
  buildProfessionalProcurementDocument
} from "./contentMapper";
import { exportFilename, saveBlob } from "./exportUtils";
import type {
  BuildDocumentInput,
  DocumentBlock,
  EvaluationMatrixRow,
  MilestoneRow,
  ProfessionalProcurementDocument,
  ProfessionalSection,
  RaciRow,
  RiskMatrixRow,
  SignatureRow
} from "./documentTypes";

type DocxModule = typeof import("docx");

export async function downloadProfessionalDocx(input: BuildDocumentInput) {
  const blob = await renderProfessionalDocxBlob(input);
  saveBlob(blob, exportFilename(input.tenderReference, "docx"));
}

export async function renderProfessionalDocxBlob(input: BuildDocumentInput): Promise<Blob> {
  const docx = await import("docx");
  const documentModel = buildProfessionalProcurementDocument(input);
  buildInternalTraceabilityRecord(input);
  const document = buildDocxDocument(documentModel, docx);
  return docx.Packer.toBlob(document);
}

function buildDocxDocument(model: ProfessionalProcurementDocument, docx: DocxModule) {
  const {
    AlignmentType,
    Document,
    Footer,
    Header,
    HeadingLevel,
    PageNumber,
    PageBreak,
    Paragraph,
    TextRun,
  } = docx;

  const children = [
    ...coverPage(model, docx),
    pageBreak(Paragraph, PageBreak),
    heading("Table des matières", HeadingLevel.HEADING_1, docx),
    ...model.sections.map((section) =>
      new Paragraph({
        children: [
          new TextRun({ text: `${section.number}. ${section.title}`, bold: true }),
          new TextRun({ text: " ........................................................................" })
        ],
        spacing: { after: 100 }
      })
    ),
    pageBreak(Paragraph, PageBreak),
    ...model.sections.flatMap((section) => renderSection(section, docx))
  ];

  return new Document({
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
        },
        {
          id: "Heading2",
          name: "Heading 2",
          basedOn: "Normal",
          next: "Normal",
          run: { size: 24, bold: true, color: "176B5C", font: "Aptos Display" },
          paragraph: { spacing: { before: 160, after: 100 } }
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
                children: [
                  new TextRun({ text: model.tenderReference, color: "66758A" })
                ]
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
        children
      }
    ]
  });
}

function coverPage(model: ProfessionalProcurementDocument, docx: DocxModule) {
  const { HeadingLevel, Paragraph, PageBreak, TextRun } = docx;
  return [
    new Paragraph({
      children: [new TextRun({ text: "EVA PROCUREMENT", bold: true, color: "176B5C", size: 24 })],
      spacing: { before: 500, after: 420 }
    }),
    new Paragraph({
      heading: HeadingLevel.TITLE,
      children: [new TextRun({ text: model.title, bold: true, color: "10253F", size: 46 })]
    }),
    new Paragraph({
      children: [new TextRun({ text: model.subtitle, color: "526276", size: 24 })],
      spacing: { after: 480 }
    }),
    documentTable(
      ["Élément", "Valeur"],
      model.controlRows.map((row) => [row.label, row.value]),
      docx
    ),
    new Paragraph({ text: "" }),
    documentTable(
      ["Version", "Date", "Objet", "Validation"],
      [["1.0", model.controlRows[3].value, "Projet initial du cahier des charges", "À valider"]],
      docx
    ),
    pageBreak(Paragraph, PageBreak),
    heading("Contrôle du document", HeadingLevel.HEADING_1, docx),
    paragraph(
      "Cette section permet de suivre la version du document, son statut de validation et les responsabilités de revue avant diffusion externe.",
      docx
    ),
    documentTable(
      ["Rôle", "Nom", "Décision", "Date"],
      [
        ["Demandeur métier", "", "", ""],
        ["Responsable achats", "", "", ""],
        ["Référent technique", "", "", ""],
        ["Juridique / conformité", "", "", ""]
      ],
      docx
    )
  ];
}

function renderSection(section: ProfessionalSection, docx: DocxModule) {
  const { HeadingLevel, Paragraph, PageBreak } = docx;
  return [
    ...(section.pageBreakBefore ? [pageBreak(Paragraph, PageBreak)] : []),
    heading(`${section.number}. ${section.title}`, HeadingLevel.HEADING_1, docx),
    ...section.blocks.flatMap((block) => renderBlock(block, docx))
  ];
}

function renderBlock(block: DocumentBlock, docx: DocxModule) {
  switch (block.kind) {
    case "paragraph":
      return [paragraph(block.text, docx)];
    case "bullets":
      return block.items.map((item) => bullet(item, docx));
    case "numbered":
      return block.items.map((item, index) => paragraph(`${index + 1}. ${item}`, docx));
    case "checklist":
      return block.items.map((item) => paragraph(`☐ ${item}`, docx));
    case "table":
      return [
        ...(block.caption ? [caption(block.caption, docx)] : []),
        documentTable(block.columns, block.rows, docx)
      ];
    case "riskMatrix":
      return [caption("Matrice des risques", docx), riskTable(block.rows, docx)];
    case "evaluationMatrix":
      return [caption("Grille d'évaluation pondérée", docx), evaluationTable(block.rows, docx)];
    case "milestones":
      return [caption("Planning prévisionnel", docx), milestoneTable(block.rows, docx)];
    case "raci":
      return [caption("Matrice de responsabilités", docx), raciTable(block.rows, docx)];
    case "signature":
      return [signatureTable(block.rows, docx)];
    case "diagram":
      return [caption(block.title, docx), diagramTable(block.steps, docx)];
  }
}

function heading(
  text: string,
  headingLevel: "Title" | "Heading1" | "Heading2" | "Heading3" | "Heading4" | "Heading5" | "Heading6",
  docx: DocxModule
) {
  const { BorderStyle, Paragraph, TextRun } = docx;
  return new Paragraph({
    heading: headingLevel,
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
    children: [new TextRun({ text: `• ${text}` })],
    indent: { left: 360, hanging: 180 },
    spacing: { after: 80 }
  });
}

function caption(text: string, docx: DocxModule) {
  const { Paragraph, TextRun } = docx;
  return new Paragraph({
    children: [new TextRun({ text, bold: true, color: "176B5C" })],
    spacing: { before: 120, after: 80 }
  });
}

function documentTable(columns: string[], rows: string[][], docx: DocxModule) {
  const { BorderStyle, Table, TableRow, WidthType } = docx;
  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    borders: tableBorders(BorderStyle, "DCE5EF"),
    rows: [
      new TableRow({
        tableHeader: true,
        children: columns.map((column) => cell(column, docx, { header: true }))
      }),
      ...rows.map(
        (row) =>
          new TableRow({
            children: columns.map((_, index) => cell(row[index] ?? "", docx, { label: index === 0 }))
          })
      )
    ]
  });
}

function riskTable(rows: RiskMatrixRow[], docx: DocxModule) {
  return documentTable(
    ["Risque", "Probabilité", "Impact", "Mesure de mitigation", "Responsable"],
    rows.map((row) => [row.risk, row.probability, row.impact, row.mitigation, row.owner]),
    docx
  );
}

function evaluationTable(rows: EvaluationMatrixRow[], docx: DocxModule) {
  return documentTable(
    ["Critère", "Pondération", "Preuve attendue"],
    rows.map((row) => [row.criterion, row.weight, row.expectedEvidence]),
    docx
  );
}

function milestoneTable(rows: MilestoneRow[], docx: DocxModule) {
  return documentTable(
    ["Phase", "Échéance cible", "Obligations du titulaire", "Preuve d'acceptation"],
    rows.map((row) => [row.phase, row.expectedTiming, row.supplierObligations, row.acceptanceEvidence]),
    docx
  );
}

function raciTable(rows: RaciRow[], docx: DocxModule) {
  return documentTable(
    ["Activité", "Responsable", "Consulté", "Informé"],
    rows.map((row) => [row.activity, row.accountable, row.consulted, row.informed]),
    docx
  );
}

function signatureTable(rows: SignatureRow[], docx: DocxModule) {
  return documentTable(
    ["Rôle", "Nom", "Décision", "Date"],
    rows.map((row) => [row.role, row.name, row.decision, row.date]),
    docx
  );
}

function diagramTable(steps: string[], docx: DocxModule) {
  return documentTable(
    ["Étape", "Description"],
    steps.map((step, index) => [`${index + 1}`, step]),
    docx
  );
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

function pageBreak(Paragraph: DocxModule["Paragraph"], PageBreak: DocxModule["PageBreak"]) {
  return new Paragraph({ children: [new PageBreak()] });
}
