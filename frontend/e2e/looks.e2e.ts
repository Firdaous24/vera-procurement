import { expect, test, type Page } from "@playwright/test";
import { Person } from "./helpers";
import { problems } from "./readable";

/** Every redesigned screen, with someone who may open it. */
const screens: Array<[login: string, address: string, heading: string | RegExp]> = [
  ["cumul", "/", "Accueil"],
  ["admin", "/", "Accueil"],
  ["acheteur", "/", "Accueil"],
  ["validateur", "/", "Accueil"],
  ["cumul", "/admin/tenders", "Appels d'offres"],
  ["cumul", "/assistant", "Que voulez-vous acheter, et pour qui ?"],
  ["cumul", "/account", "Mon compte"],
  ["cumul", "/admin/connections", "Connexions"],
  ["cumul", "/approvals", "À valider"],
  ["cumul", "/approvals?vue=traitees", "À valider"],
  ["cumul", "/admin/actions?portee=team", "Mes actions"],
  ["cumul", "/admin/actions?portee=team&vue=echeances&etat=all", "Mes actions"],
  ["cumul", "/admin/users", "Utilisateurs"],
  ["cumul", "/admin/audit", "Journal"],
  ["cumul", "/nulle-part", "Page introuvable"]
];

const looks = [
  { name: "light", theme: "light", width: 1440, height: 900 },
  { name: "dark", theme: "dark", width: 1440, height: 900 },
  { name: "phone", theme: "light", width: 390, height: 844 },
  { name: "dark phone", theme: "dark", width: 390, height: 844 }
];

for (const look of looks) {
  test(`every screen is readable: ${look.name}`, async ({ browser }) => {
    for (const login of new Set(screens.map(([name]) => name))) {
      const { page } = await Person.signIn(browser, login);
      await prepare(page, look);
      for (const [, address, heading] of screens.filter(([name]) => name === login)) {
        await page.goto(address);
        await expect(page.getByRole("heading", { name: heading }).first()).toBeVisible();
        expect(await problems(page), `${address}, ${look.name}`).toEqual([]);
      }
    }
  });
}

test("the sign-in screen is readable, then opens the application with the keyboard", async ({ page }) => {
  await prepare(page, looks[1]);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Se connecter" })).toBeVisible();
  expect(await problems(page)).toEqual([]);
  await page.keyboard.press("Tab");
  await page.keyboard.type("acheteur@exemple.test");
  await page.keyboard.press("Tab");
  await page.keyboard.type("Essai-navigateur-2026");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("navigation", { name: "Menu principal" })).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Aller au contenu" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
});

async function prepare(page: Page, { theme, width, height }: (typeof looks)[number]) {
  await page.setViewportSize({ width, height });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.addInitScript((value) => localStorage.setItem("eva.theme", value), theme);
}
