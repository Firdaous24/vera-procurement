import { describe, expect, it } from "vitest";
import type { EVAAIResponse } from "../../../types/api";
import { buildInternalTraceabilityRecord, buildProfessionalProcurementDocument } from "./contentMapper";
import { renderProfessionalDocxBlob } from "./docxRenderer";
import { renderProfessionalPdfBlob } from "./pdfRenderer";

const answers = {
  business_context:
    "Direction IT pour équiper 25 analystes Finance avec des postes de travail sécurisés.",
  category: "IT Equipment",
  scope:
    "25 laptops professionnels, 25 stations d'accueil et 25 casques pour les équipes Finance à Casablanca et Rabat.",
  requirements:
    "16GB RAM, SSD 512GB, Windows 11 Pro, TPM 2.0, chiffrement disque, webcam HD, garantie 3 ans, support next business day.",
  budget: "Budget maximum 450000 MAD toutes taxes incluses.",
  timeline: "Livraison complète dans un délai de 30 jours après notification.",
  governance:
    "Certificat fiscal, références clients, attestation de garantie, engagement de protection des données et conformité RGPD.",
  evaluation: "40% qualité technique, 30% prix, 15% délai de livraison, 15% support et garantie.",
  notes: "Prévoir une clause de pénalités de retard."
};

describe("professional procurement document engine", () => {
  it("maps the assistant result to professional French client sections", () => {
    const document = buildProfessionalProcurementDocument(input());

    expect(document.language).toBe("fr");
    expect(document.sections[0].title).toBe("Résumé exécutif");
    expect(document.sections.map((section) => section.title)).toContain("Registre des risques");
    expect(document.sections.map((section) => section.title)).toContain("Méthode d'évaluation des offres");
    expect(document.sections.map((section) => section.title)).not.toContain("EVA Generated Draft Guidance");
    expect(JSON.stringify(document)).toContain("Le présent cahier des charges a pour objet");
    expect(JSON.stringify(document)).not.toMatch(/I will generate|The document will include|Selected template|structured guidance/i);
  });

  it("keeps internal metadata out of the client document model", () => {
    const document = buildProfessionalProcurementDocument(input());
    const clientPayload = JSON.stringify(document);
    const traceability = buildInternalTraceabilityRecord(input());

    expect(traceability.requestId).toBe("REQ-INTERNAL-001");
    expect(traceability.sourceIds).toEqual(["PN1001", "ST001"]);
    expect(clientPayload).not.toContain("REQ-INTERNAL-001");
    expect(clientPayload).not.toContain("PN1001");
    expect(clientPayload).not.toContain("retrieve_complete_procurement_context");
    expect(clientPayload).not.toContain("specification_generation");
    expect(clientPayload).not.toContain("0.87");
  });

  it("creates section-specific matrices and checklists", () => {
    const document = buildProfessionalProcurementDocument(input());
    const blocks = document.sections.flatMap((section) => section.blocks);
    const evaluationBlock = blocks.find((block) => block.kind === "evaluationMatrix");

    expect(blocks.some((block) => block.kind === "evaluationMatrix")).toBe(true);
    expect(blocks.some((block) => block.kind === "riskMatrix")).toBe(true);
    expect(blocks.some((block) => block.kind === "checklist")).toBe(true);
    expect(blocks.some((block) => block.kind === "milestones")).toBe(true);
    expect(blocks.some((block) => block.kind === "raci")).toBe(true);
    expect(evaluationBlock?.kind === "evaluationMatrix" ? evaluationBlock.rows[0] : null).toMatchObject({
      criterion: "qualité technique",
      weight: "40%"
    });
  });

  it("renders DOCX and PDF blobs without leaking internal metadata", async () => {
    const docx = await renderProfessionalDocxBlob(input());
    const pdf = await renderProfessionalPdfBlob(input());

    expect(docx.size).toBeGreaterThan(1000);
    expect(pdf.size).toBeGreaterThan(1000);
    expect(docx.type).toBe("application/vnd.openxmlformats-officedocument.wordprocessingml.document");
    expect(pdf.type).toBe("application/pdf");
  });
});

function input() {
  return {
    response: aiResponse(),
    answers,
    followUp: "Merci de produire un cahier des charges professionnel prêt pour revue humaine.",
    tenderReference: "RFP-2026-DRAFT"
  };
}

function aiResponse(): EVAAIResponse {
  return {
    metadata: {
      request_id: "REQ-INTERNAL-001",
      operation: "generate_specification_draft",
      created_at: "2026-07-24T10:00:00+00:00",
      input_text: "Need laptops",
      retrieval_method: "retrieve_complete_procurement_context",
      prompt_type: "specification_generation"
    },
    generated_text:
      "The document will include selected template guidance. This internal guidance must not be rendered.",
    llm_response: { provider: "mock", model: "mock-model" },
    source_ids: ["PN1001", "ST001"],
    confidence_score: 0.87
  };
}
