import { describe, expect, it } from "vitest";
import { criterionName, durationText, serverText, serverTexts } from "./serverTexts";

describe("texts of the server", () => {
  it("puts known sentences in French, with their values", () => {
    expect(serverText("PDF is malformed or unreadable.")).toBe("Le PDF est illisible.");
    expect(serverText("Delivery lead time is 45.0 days, maximum accepted is 30 days.")).toBe("45 jours proposés, 30 jours au maximum.");
    expect(serverText("Warranty is 24, minimum required is 36.")).toBe("24 proposé, 36 au minimum.");
    expect(serverText("Response completeness is 71.43%; missing: warranty, currency.")).toBe("Il manque : garantie, devise.");
    expect(serverText("Conflicting total_price values were detected; field was left missing.")).toContain("« prix total »");
    expect(serverText("Supplier response was manually assigned to tender AO-2026-001. Reason: Appel reçu.")).toBe(
      "Offre rattachée à la main à AO-2026-001. Motif : Appel reçu."
    );
    expect(criterionName("Commercial price")).toBe("Prix");
  });

  it("shows an unknown sentence as it is, and each remark once", () => {
    expect(serverText("Something new happened.")).toBe("Something new happened.");
    expect(serverTexts(["Human assignment is required.", "", "Human assignment is required."])).toHaveLength(1);
  });

  it("writes a length of time in French", () => {
    expect(durationText("1 day")).toBe("1 jour");
    expect(durationText("10 business days")).toBe("10 jours ouvrés");
    expect(durationText("sous huitaine")).toBe("sous huitaine");
  });

  it("explains a refusal of the server", () => {
    expect(serverText("At least one active administrator is required.")).toBe("Il faut garder au moins un administrateur actif.");
    expect(serverText("Password must contain 12 to 128 characters.")).toBe("Le mot de passe doit contenir de 12 à 128 caractères.");
    expect(serverText("Cannot start a resolved action.")).toBe("L'état de cette action a changé. Rechargez la page.");
  });
});
