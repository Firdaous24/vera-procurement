import { expect, test } from "@playwright/test";
import { Person } from "./helpers";
import { problems } from "./readable";

test("une action est prise en charge, attribuée, puis racontée dans le journal", async ({ browser }) => {
  const buyer = await Person.signIn(browser, "acheteur");
  const validator = await Person.signIn(browser, "validateur");
  const { reference } = await buyer.submitDocument();
  const { page } = buyer;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`/admin/actions?portee=team&recherche=${reference}`);
  await page.getByRole("row", { name: new RegExp(reference) }).getByRole("link").first().click();
  await page.getByRole("button", { name: "Je m'en occupe" }).click();
  const id = decodeURIComponent(new URL(page.url()).pathname.split("/").pop() ?? "");
  await expect(page.getByRole("button", { name: "Commencer" })).toBeVisible();
  await page.getByRole("button", { name: "Attribuer" }).click();
  await page.getByLabel("Responsable").selectOption({ label: "Chama Collègue" });
  await page.getByRole("button", { name: "Enregistrer le responsable" }).click();
  await expect(page.locator(".facts")).toContainText("Chama Collègue");
  await page.reload();
  await expect(page.locator(".facts")).toContainText("Chama Collègue");
  await page.getByRole("link", { name: "Toutes les actions" }).click();
  await expect(page).toHaveURL(new RegExp(`recherche=${reference}`));

  // The colleague is reminded on every page: a decision is expected within a day.
  const colleague = await Person.signIn(browser, "collegue");
  await colleague.page.goto("/admin/tenders");
  await colleague.page.getByRole("button", { name: /^Rappels : \d/ }).click();
  await colleague.page.setViewportSize({ width: 390, height: 844 });
  const list = (await colleague.page.locator(".popover.open").boundingBox())!;
  expect([list.x >= 0, list.x + list.width <= 390]).toEqual([true, true]);
  await colleague.page.locator(".reminders").getByRole("link").first().click();
  await expect(colleague.page.getByRole("heading", { name: "Donner une décision" })).toBeVisible();

  await page.goto(`/admin/audit?dossier=${reference}`);
  await expect(page.getByRole("heading", { name: "Journal" })).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: /acheteur/i }).first()).toBeVisible();

  // Someone who only decides may read, and the server refuses the rest.
  await validator.page.goto(`/admin/actions/${encodeURIComponent(id)}`);
  await expect(validator.page.getByText(/Un acheteur peut la modifier/)).toBeVisible();
  await expect(validator.page.getByRole("button", { name: "Attribuer" })).toHaveCount(0);
  await validator.call("POST", `/tenders/actions/managed/${encodeURIComponent(id)}/start`, undefined, 403);
});

test("les anciennes adresses mènent aux échéances", async ({ browser }) => {
  const { page } = await Person.signIn(browser, "acheteur");
  for (const address of ["/sla", "/admin/sla"]) {
    await page.goto(address);
    await expect(page.getByRole("button", { name: "Échéances" })).toHaveAttribute("aria-pressed", "true");
  }
});

test("un compte est créé, change de rôle seulement après enregistrement, puis est désactivé", async ({ browser }) => {
  const admin = await Person.signIn(browser, "admin");
  const { page } = admin;
  await page.emulateMedia({ reducedMotion: "reduce" });
  const name = `Essai ${Date.now()}`;
  await page.goto("/admin/users");
  await page.getByRole("button", { name: "Créer un compte" }).click();
  const creation = page.getByRole("dialog");
  await creation.getByLabel("Nom").fill(name);
  await creation.getByLabel("Adresse e-mail").fill(`essai-${Date.now()}@exemple.test`);
  await creation.getByRole("button", { name: "Créer un compte" }).click();
  await expect(page.getByRole("dialog", { name: "Mot de passe provisoire" }).locator("code")).not.toBeEmpty();
  expect(await problems(page)).toEqual([]);
  await page.getByRole("button", { name: "Je l'ai transmis" }).click();

  const row = page.getByRole("row", { name: new RegExp(name) });
  await row.getByRole("button").click();
  await page.getByRole("checkbox", { name: "Validateur" }).check();
  expect(await problems(page)).toEqual([]);
  await page.getByRole("button", { name: "Fermer" }).click();
  await expect(row).not.toContainText("Validateur");
  await row.getByRole("button").click();
  await page.getByRole("checkbox", { name: "Validateur" }).check();
  await page.getByRole("button", { name: "Enregistrer les rôles" }).click();
  await expect(row).toContainText("Acheteur, Validateur");

  await page.getByRole("button", { name: "Désactiver le compte" }).click();
  await page.getByRole("dialog", { name: "Désactiver ce compte ?" }).getByRole("button", { name: "Désactiver le compte" }).click();
  await expect(row).toContainText("Désactivé");
});

test("son propre compte n'est pas modifiable, et un acheteur n'ouvre pas les comptes", async ({ browser }) => {
  const { page } = await Person.signIn(browser, "admin");
  await page.goto("/admin/users");
  await page.getByRole("row", { name: /admin@exemple.test/ }).getByRole("button").click();
  await expect(page.getByText(/C'est votre compte/)).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(0);

  const buyer = await Person.signIn(browser, "acheteur");
  await buyer.page.goto("/admin/users");
  await expect(buyer.page.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
  await buyer.call("GET", "/auth/users", undefined, 403);
});

test("la page des connexions explique un refus de Google", async ({ browser }) => {
  const { page } = await Person.signIn(browser, "admin");
  await page.goto("/admin/connections?gmail=refused");
  await expect(page.getByText("Google n'a pas donné son accord. Rien n'a changé.")).toBeVisible();
});
