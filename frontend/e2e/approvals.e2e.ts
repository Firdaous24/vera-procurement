import { expect, test } from "@playwright/test";
import { Person } from "./helpers";

test("un document soumis est lu, renvoyé avec un motif, et la décision est unique", async ({ browser }) => {
  const buyer = await Person.signIn(browser, "acheteur");
  const { validationId, sessionId, generationId } = await buyer.submitDocument();
  const { page } = await Person.signIn(browser, "validateur");

  await page.goto(`/approvals?id=${validationId}`);
  await expect(page.getByRole("article", { name: "Texte soumis" })).toContainText("Le titulaire s'engage");
  const submit = page.getByRole("button", { name: "Enregistrer la décision" });
  await expect(submit).toBeDisabled();
  await page.getByRole("radio", { name: "Demander des modifications" }).check();
  await expect(submit).toBeDisabled();
  await page.getByLabel("Motif (obligatoire)").fill("Précisez la garantie.");
  await submit.click();
  await expect(page.getByText("Décision enregistrée.")).toBeVisible();

  const validator = await Person.signIn(browser, "validateur");
  await validator.call("POST", `/validation/${validationId}/decision`, { status: "approved" }, 409);
  const run = await buyer.call<{ status: string; approved_by_name: string | null }>(
    "GET",
    `/procurement/sessions/${sessionId}/ai/specifications/${generationId}`
  );
  expect(run.status).toBe("changes_requested");
  expect(run.approved_by_name).toBeNull();
});

test("un choix de fournisseur est approuvé, puis le marché est attribué", async ({ browser }) => {
  const buyer = await Person.signIn(browser, "acheteur");
  const { validationId } = await buyer.requestSupplierChoice(`RFP-2026-E${Date.now() % 100000}`);
  const { page } = await Person.signIn(browser, "validateur");

  await page.goto(`/approvals?id=${validationId}`);
  await expect(page.getByText(/Proposition automatique à vérifier/)).toBeVisible();
  await page.getByRole("radio", { name: "Approuver" }).check();
  await page.getByRole("button", { name: "Enregistrer la décision" }).click();
  await page.getByRole("radio", { name: "Marché attribué" }).check();
  await page.getByLabel("Fournisseur retenu").selectOption({ index: 1 });
  await page.getByRole("button", { name: "Enregistrer l'attribution" }).click();
  await expect(page.getByText("Attribution enregistrée.")).toBeVisible();

  await page.getByRole("button", { name: /Déjà traitées/ }).click();
  await page.goto(`/approvals?vue=traitees&id=${validationId}`);
  await expect(page.getByText(/Marché attribué : Atlas/).first()).toBeVisible();
});

test("sa propre demande est laissée à une autre personne", async ({ browser }) => {
  const person = await Person.signIn(browser, "cumul");
  const { validationId } = await person.submitDocument();
  await person.page.goto(`/approvals?id=${validationId}`);
  await expect(person.page.getByText(/À traiter par une autre personne/)).toBeVisible();
  await expect(person.page.getByRole("radio")).toHaveCount(0);
  await person.call("POST", `/validation/${validationId}/decision`, { status: "approved" }, 403);
});
