import { expect, test } from "@playwright/test";
import { Person } from "./helpers";

test("home and registry follow a document from its writing to its approval", async ({ browser }) => {
  const buyer = await Person.signIn(browser, "acheteur");
  const { reference, sessionId } = await buyer.writeDocument();

  await buyer.page.goto(`/admin/tenders?search=${reference}`);
  const row = buyer.page.getByRole("row", { name: new RegExp(reference) });
  await expect(row).toContainText("Relire le cahier des charges");
  await expect(row).toContainText("Amal Acheteur");
  await row.getByRole("button").click();
  await buyer.page.getByRole("link", { name: "Reprendre avec VERA" }).click();
  await expect(buyer.page).toHaveURL(new RegExp(`dossier=${sessionId}`));

  const { validationId, reference: submitted } = await buyer.submitDocument();
  const validator = await Person.signIn(browser, "validateur");
  const home = await validator.call<{ tasks: Array<{ validation_id: string; due_at: string | null }> }>("GET", "/home");
  expect(home.tasks.find((task) => task.validation_id === validationId)?.due_at).toBeTruthy();

  await validator.page.goto("/");
  await expect(validator.page.getByRole("region", { name: "Quoi faire maintenant" })).toBeVisible();
  await validator.call("POST", `/validation/${validationId}/decision`, { status: "approved" });
  await buyer.page.goto(`/admin/tenders?search=${submitted}`);
  await expect(buyer.page.getByRole("row", { name: new RegExp(submitted) })).toContainText("Offres attendues");

  const [download] = await Promise.all([
    buyer.page.waitForEvent("download"),
    buyer.page.getByRole("button", { name: "Exporter en CSV" }).click()
  ]);
  expect(download.suggestedFilename()).toBe("appels-offres.csv");
});

test("the administrator sees services without secrets, and no task of others", async ({ browser }) => {
  const admin = await Person.signIn(browser, "admin");
  await admin.page.goto("/");
  await expect(admin.page.getByText("Simulé, sans IA")).toBeVisible();
  await expect(admin.page.getByText("Non configurée").first()).toBeVisible();
  await admin.call("GET", "/validations", undefined, 403);
});
