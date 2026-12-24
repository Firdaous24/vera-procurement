import type { Page } from "@playwright/test";

/**
 * Offers can only come from a real mailbox, which the tests never open.
 * The answers of the server about them are therefore written here.
 */
export async function showOffers(page: Page, reference: string): Promise<void> {
  const at = "2026-12-20T10:00:00+00:00";
  const offer = (id: string, name: string, values: Record<string, unknown>, more: Record<string, unknown> = {}) => ({
    response_id: id,
    extracted_fields: Object.entries({ supplier_name: name, supplier_email: `offres@${id}.test`, ...values }).map(([field, value]) => ({
      field,
      value
    })),
    missing_fields: [],
    warnings: [],
    sources: [{ filename: `Offre_technique_${id}_version_definitive.pdf`, extraction_status: "completed" }],
    tender_resolution_status: "resolved",
    tender_resolution_warnings: [],
    requires_human_tender_assignment: false,
    ...more
  });
  const criterion = (criterion_id: string, criterion_name: string, passed: boolean, explanation: string) => ({
    criterion_id,
    criterion_name,
    passed,
    explanation,
    mandatory: criterion_id !== "warranty"
  });
  const evaluation = (id: string, name: string, days: number) => ({
    evaluation_id: id,
    supplier_name: name,
    mandatory_failures: days > 30 ? ["delivery_lead_time"] : [],
    warnings: [],
    criterion_results: [
      criterion("total_price", "Commercial price", true, "Commercial price is present."),
      criterion("delivery_lead_time", "Delivery lead time", days <= 30, `Delivery lead time is ${days} days, maximum accepted is 30 days.`),
      criterion("warranty", "Warranty", true, "Warranty is 36, minimum required is 24.")
    ]
  });
  const ranked = (id: string, name: string, total_price: number, delivery_days: number) => ({
    evaluation_id: id,
    supplier_name: name,
    total_price,
    currency: "MAD",
    delivery_days,
    warranty_months: 36,
    mandatory_failure_count: delivery_days > 30 ? 1 : 0
  });
  const answers: Record<string, unknown> = {
    "gmail/supplier-responses": {
      responses: [
        offer("atlas", "Atlas Informatique", {
          total_price: 412000,
          currency: "MAD",
          delivery_lead_time: "25 days",
          warranty: "36 months",
          quotation_reference: "ATL-2026-118"
        }),
        offer("nador", "Nador Systèmes", { total_price: 398500, currency: "MAD", delivery_lead_time: "45 days" }, {
          missing_fields: ["warranty"],
          tender_resolution_status: "ambiguous",
          tender_resolution_warnings: ["Multiple existing tenders were detected in supplier evidence."],
          requires_human_tender_assignment: true
        })
      ]
    },
    "gmail/supplier-evaluations": { evaluations: [evaluation("atlas", "Atlas Informatique", 25), evaluation("nador", "Nador Systèmes", 45)] },
    "gmail/latest-comparison": {
      ranked_suppliers: [ranked("atlas", "Atlas Informatique", 412000, 25), ranked("nador", "Nador Systèmes", 398500, 45)],
      comparison_warnings: []
    },
    "gmail/recommendation": {
      recommended_supplier: "Atlas Informatique",
      recommendation_reasons: ["The supplier has no mandatory evaluation failures."],
      recommendation_warnings: ["The recommended supplier evaluation completed with warnings."],
      blocked_reasons: [],
      created_at: at
    }
  };
  for (const [path, data] of Object.entries(answers)) {
    await page.route(
      (url) => url.pathname.endsWith(`/tenders/${reference}/${path}`),
      (route) =>
        route.fulfill({
          json: { status: "ok", data },
          headers: { "access-control-allow-origin": new URL(page.url()).origin, "access-control-allow-credentials": "true" }
        })
    );
  }
}
