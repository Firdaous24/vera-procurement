import { expect, test } from "@playwright/test";
import { Person } from "./helpers";
import { problems } from "./readable";

test("an answer of an approved file is found, read, then taken again in a new one", async ({ browser }) => {
  const buyer = await Person.signIn(browser, "acheteur");
  const validator = await Person.signIn(browser, "validateur");
  const { reference } = await buyer.saveTender(validator);
  const created = await buyer.call<{ session: { session_id: string; revision_number: number } }>("POST", "/procurement/sessions", {});
  const id = created.session.session_id;
  await buyer.call("PATCH", `/procurement/sessions/${id}/answers/batch`, {
    expected_revision: created.session.revision_number,
    answers: [
      { question_id: "project_overview_primary", answer: "Ordinateurs portables des commerciaux" },
      { question_id: "current_situation_primary", skipped: true },
      { question_id: "scope_primary", answer: "Quantité demandée : 8 ordinateurs portables." },
      { question_id: "functional_requirements_primary", answer: "Travail en déplacement." },
      { question_id: "technical_requirements_primary", skipped: true }
    ]
  });
  const { page } = buyer;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`/assistant?dossier=${id}`);
  await expect(page.getByRole("heading", { name: "Quelles protections faut-il exiger ?" })).toBeVisible();
  await page.getByRole("button", { name: "Reprendre d'un dossier approuvé" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/En commun : .*ordinateurs/).first()).toBeVisible();
  await dialog.getByLabel("Chercher d'autres dossiers").fill("introuvable");
  await dialog.getByRole("button", { name: "Chercher" }).click();
  await expect(dialog.getByText("Aucun dossier approuvé ne contient ces mots.")).toBeVisible();
  await dialog.getByLabel("Chercher d'autres dossiers").fill("portables");
  await dialog.getByRole("button", { name: "Chercher" }).click();
  await expect(dialog.getByText(/Approuvé par Sami Validateur/).first()).toBeVisible();
  expect(await problems(page)).toEqual([]);
  // The latest approval comes first among equals; any of them has the same answer here.
  await dialog.getByRole("button", { name: /Reprendre cette réponse/ }).first().click();
  await expect(page.getByText(/Repris du dossier/)).toBeVisible();
  await page.getByRole("button", { name: "Valider ma réponse" }).click();
  await expect(page.getByRole("region", { name: "Vos réponses" })).toContainText("Chiffrement du disque et double authentification.");
  await expect(page.getByRole("region", { name: "Vos réponses" })).toContainText(/Repris du dossier AO-/);
  expect(reference).toMatch(/^AO-/);
  // On a phone, the header stays on one line beside the bell and the saving mark.
  await page.setViewportSize({ width: 390, height: 844 });
  expect((await page.getByRole("banner").boundingBox())!.height).toBeLessThan(70);
});
