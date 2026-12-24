import { expect, test } from "@playwright/test";
import { Person } from "./helpers";
import { showOffers } from "./offers";
import { problems } from "./readable";

test("a complete file shows the approved text, who approved it, then the decision on the supplier", async ({ browser }) => {
  const buyer = await Person.signIn(browser, "acheteur");
  const validator = await Person.signIn(browser, "validateur");
  const { reference } = await buyer.saveTender(validator);
  const { page } = buyer;
  await page.goto(`/admin/tenders/${reference}`);
  await page.getByRole("link", { name: "Lire le cahier des charges" }).click();
  await expect(page.getByRole("article")).toContainText("Le titulaire s'engage");
  await expect(page.getByText(/^Approuvé par .+, le /)).toBeVisible();
  await expect(page.getByRole("button", { name: "Corriger" })).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("link", { name: "Cahier des charges" })).toHaveAttribute("aria-current", "page");

  await buyer.requestSupplierChoice(reference);
  await validator.page.goto(`/admin/tenders/${reference}?onglet=validation`);
  await validator.page.getByRole("link", { name: "Donner ma décision" }).click();
  await expect(validator.page).toHaveURL(/\/approvals\?id=/);
  await page.goto(`/admin/tenders/${reference}?onglet=validation`);
  await expect(page.getByText("Un validateur doit donner sa décision.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Donner ma décision" })).toHaveCount(0);
});

test("the eight parts of a file are readable, on a screen and on a phone", async ({ browser }) => {
  const buyer = await Person.signIn(browser, "acheteur");
  const { reference } = await buyer.saveTender(await Person.signIn(browser, "validateur"));
  const { page } = buyer;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await showOffers(page, reference);
  for (const [theme, width, height] of [["light", 1440, 900], ["dark", 390, 844]] as const) {
    await page.setViewportSize({ width, height });
    await page.evaluate((value) => localStorage.setItem("eva.theme", value), theme);
    await page.goto(`/admin/tenders/${reference}`);
    const parts = page.getByRole("navigation", { name: "Parties du dossier" });
    await expect(parts.getByRole("link")).toHaveCount(8);
    for (const part of await parts.getByRole("link").all()) {
      await part.click();
      await expect(part).toHaveAttribute("aria-current", "page");
      await expect(part).toBeInViewport({ ratio: 0.9 });
      expect(await problems(page), `${await part.textContent()}, ${theme}`).toEqual([]);
    }
  }
});
