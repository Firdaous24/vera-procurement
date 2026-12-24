import { expect, test } from "@playwright/test";
import { Person } from "./helpers";

test("filters survive the back button, a reload and the next visit; the sheet gives the focus back", async ({ browser }) => {
  const person = await Person.signIn(browser, "acheteur");
  await person.writeDocument();
  const { page } = person;
  await page.goto("/admin/tenders");
  const stages = page.getByRole("group", { name: "Filtrer par étape" });
  await stages.getByRole("button", { name: /^Rédaction/ }).click();
  await expect(page).toHaveURL(/stage=drafting/);
  await page.getByRole("combobox", { name: "Responsable", exact: true }).selectOption({ label: "Moi" });
  await expect(page).toHaveURL(/owner=me/);
  await page.goBack();
  await expect(page).not.toHaveURL(/owner=me/);
  await expect(page.getByRole("combobox", { name: "Responsable", exact: true })).toHaveValue("");
  await page.goForward();
  await page.reload();
  await expect(page.getByRole("combobox", { name: "Responsable", exact: true })).toHaveValue("me");

  await page.getByRole("navigation", { name: "Menu principal" }).getByRole("link", { name: "Accueil" }).click();
  await page.getByRole("navigation", { name: "Menu principal" }).getByRole("link", { name: "Appels d'offres" }).click();
  await expect(page).toHaveURL(/stage=drafting&owner=me/);

  const line = page.getByRole("row").nth(1).getByRole("button");
  await line.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(line).toBeFocused();

  await page.getByRole("searchbox").fill("aucun dossier de ce nom");
  await expect(page.getByRole("heading", { name: "Aucun dossier ne correspond" })).toBeVisible();
  await page.getByRole("button", { name: "Effacer les filtres" }).click();
  await expect(page).toHaveURL(/\/admin\/tenders$/);
});
