import { expect, test } from "@playwright/test";
import { Person } from "./helpers";
import { problems } from "./readable";

test("the offers are scored with the points of the document, and a validator decides", async ({ browser }) => {
  test.setTimeout(120_000);
  const buyer = await Person.signIn(browser, "acheteur");
  const validator = await Person.signIn(browser, "validateur");
  const { reference } = await buyer.saveTender(validator);
  // The points of the document: technique 40, prix 30, délai 15, support 15.
  await buyer.receiveOffers(reference, [
    { name: "Atlas", total_price: 100000, delivery_lead_time: { value: 30, unit: "days" }, warranty: "3 ans" },
    { name: "Nador", total_price: 80000, warranty: "36 mois" }
  ]);
  const { page } = buyer;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`/admin/tenders/${reference}?onglet=comparaison`);
  await expect(page.getByText("Nador n'est pas classé. Il manque : technique, délai, support.")).toBeVisible();

  await page.getByRole("link", { name: "Proposition" }).click();
  await expect(page.getByRole("button", { name: "Demander la décision" })).toBeDisabled();

  await page.getByRole("link", { name: "Évaluation" }).click();
  const enter = async (button: string, field: string | RegExp, value: string, reason: string, why: string) => {
    await page.getByRole("button", { name: button }).click();
    await page.getByLabel(field).fill(value);
    await page.getByLabel(reason).fill(why);
    await page.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(page.getByLabel(field)).toHaveCount(0);
  };
  await enter("Noter : Technique, Atlas", "Technique : note de 0 à 20", "16", "Pourquoi cette note", "Répond à tout");
  await enter("Noter : Support, Atlas", "Support : note de 0 à 20", "10", "Pourquoi cette note", "Support à Casablanca");
  await enter("Noter : Technique, Nador", "Technique : note de 0 à 20", "10", "Pourquoi cette note", "Écran trop petit");
  await enter("Noter : Support, Nador", "Support : note de 0 à 20", "10", "Pourquoi cette note", "Support à Rabat");
  // 32 + 30 × 80 000 / 100 000 + 15 + 7,5
  await expect(page.getByText("Total : 78,5 points")).toBeVisible();
  await enter("Compléter : Délai, Nador", "Délai de livraison, en jours", "45", "D'où vient cette valeur", "Message du fournisseur");
  // 20 + 30 + 15 × 30 / 45 + 7,5
  await expect(page.getByText("Total : 67,5 points")).toBeVisible();
  await expect(page.getByText(/Saisi par .+ : Message du fournisseur/)).toBeVisible();

  for (const [theme, width, height] of [["light", 1440, 900], ["dark", 390, 844]] as const) {
    await page.setViewportSize({ width, height });
    await page.evaluate((value) => localStorage.setItem("eva.theme", value), theme);
    for (const part of ["evaluation", "comparaison", "proposition"]) {
      await page.goto(`/admin/tenders/${reference}?onglet=${part}`);
      await expect(page.getByRole("link", { name: "Proposition" })).toBeVisible();
      expect(await problems(page), `${part}, ${theme}`).toEqual([]);
      await page.screenshot({ path: `test-results/scoring-${part}-${theme}.png`, fullPage: true });
    }
  }
  await expect(page.getByRole("heading", { name: "Atlas" })).toBeVisible();
  await page.getByRole("button", { name: "Demander la décision" }).click();
  await expect(page.getByText(/Un validateur doit décider/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Demander la décision" })).toHaveCount(0);

  await buyer.receiveOffers(reference, [{ name: "Tardif", total_price: 1000 }]);
  const review = validator.page;
  await review.emulateMedia({ reducedMotion: "reduce" });
  await review.goto(`/admin/tenders/${reference}?onglet=validation`);
  await review.getByRole("link", { name: "Donner ma décision" }).click();
  await expect(review.getByText(/Les offres ont changé depuis cette demande/)).toBeVisible();
  await expect(review.getByRole("table", { name: "Notation des offres" })).not.toContainText("Tardif");
  await expect(review.getByRole("list", { name: "Calcul de Nador" })).toContainText("15 × 30 / 45 = 10");
  expect(await problems(review), "à valider").toEqual([]);
  await review.screenshot({ path: "test-results/scoring-approval.png", fullPage: true });
  await review.getByRole("radio", { name: "Approuver" }).check({ force: true });
  await review.getByRole("button", { name: "Enregistrer la décision" }).click();
  // The validator may choose another supplier than the first one.
  await review.getByRole("radio", { name: "Marché attribué" }).check({ force: true });
  await review.getByLabel("Fournisseur retenu").selectOption({ label: "Nador" });
  await review.getByRole("button", { name: "Enregistrer l'attribution" }).click();
  await expect(review.getByText("Attribution enregistrée.")).toBeVisible();
  await page.goto(`/admin/tenders/${reference}?onglet=validation`);
  await expect(page.getByText("Nador", { exact: true })).toBeVisible();
});
