import { expect, test, type Page } from "@playwright/test";
import { Person } from "./helpers";

const ask = (page: Page, question: string) => expect(page.getByRole("heading", { level: 1, name: question })).toBeVisible();
const confirm = (page: Page) => page.getByRole("button", { name: "Valider ma réponse" }).click();

/** Move with the Tab key, as someone without a mouse does. */
async function tabTo(page: Page, name: string | RegExp) {
  for (let step = 0; step < 60; step += 1) {
    await page.keyboard.press("Tab");
    const label = await page.evaluate(() => {
      const element = document.activeElement as HTMLInputElement | null;
      return (element?.getAttribute("aria-label") ?? element?.labels?.[0]?.textContent ?? element?.textContent ?? "").trim();
    });
    if (typeof name === "string" ? label.startsWith(name) : name.test(label)) return;
  }
  throw new Error(`${name} cannot be reached with the keyboard`);
}

test("the whole file is written with the keyboard, for a service without quantity", async ({ browser }) => {
  test.setTimeout(60_000);
  const { page } = await Person.signIn(browser, "acheteur");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/assistant");
  await ask(page, "Que voulez-vous acheter, et pour qui ?");
  await tabTo(page, "Objet du marché");
  await page.keyboard.type("Entretien des bureaux de Rabat");
  await page.keyboard.press("Control+Enter");

  await ask(page, "Combien, et pour quels sites ?");
  await tabTo(page, "Avec quantités");
  await page.keyboard.press("ArrowRight");
  await tabTo(page, "Ce qui est attendu, et où");
  await page.keyboard.type("Entretien hebdomadaire, deux étages");
  await page.keyboard.press("Control+Enter");

  await ask(page, "À quoi servira cet achat au quotidien ?");
  await tabTo(page, "Travail quotidien des équipes");
  await page.keyboard.press("Space");
  await page.keyboard.press("Control+Enter");

  await ask(page, "Quelles protections faut-il exiger ?");
  await tabTo(page, "Je ne sais pas encore");
  await page.keyboard.press("Enter");

  await ask(page, "Quel est votre budget maximal ?");
  await tabTo(page, "Montant maximal");
  await page.keyboard.type("120 000 DH");
  await expect(page.getByText(/Compris : 120\s000/)).toBeVisible();
  await page.keyboard.press("Control+Enter");

  await ask(page, "Pour quand en avez-vous besoin ?");
  await tabTo(page, "Date ou délai");
  await page.keyboard.type("sous 30 jours");
  await page.keyboard.press("Control+Enter");

  await ask(page, "Qu'est-ce qui compte le plus pour vous ?");
  await page.keyboard.press("Control+Enter");
  await expect(page.getByRole("alert")).toContainText("Il reste 100 points");
  await tabTo(page, "Points pour Technique");
  await page.keyboard.press("End");
  await page.keyboard.press("Control+Enter");

  await ask(page, "Qu'est-ce qui vous inquiète le plus ?");
  await tabTo(page, "Qualité insuffisante");
  await page.keyboard.press("Space");
  await page.keyboard.press("Control+Enter");

  await ask(page, "Vos réponses sont complètes");
  await expect(page.getByText(/Une section reste à préciser/)).toBeVisible();
  // No warranty and no support were given: the page says so, and lets the buyer go on.
  await expect(page.getByText(/points peuvent être mal compris/)).toBeVisible();
  await tabTo(page, "Voir ces points");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/Aucune garantie demandée/)).toBeVisible();
  await tabTo(page, "Rédiger le document");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("article", { name: "Cahier des charges" })).toContainText("Entretien des bureaux de Rabat", {
    timeout: 30_000
  });
  await tabTo(page, "Relire le prochain passage");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Garder" }).first()).toBeFocused();
});

test("a question left for later is answered afterwards, on another browser", async ({ browser }) => {
  const first = await Person.signIn(browser, "collegue");
  await first.page.goto("/assistant");
  await first.page.getByLabel("Objet du marché").fill("Location de deux véhicules");
  await confirm(first.page);
  await ask(first.page, "Combien, et pour quels sites ?");
  await first.page.getByRole("button", { name: "Je ne sais pas encore" }).click();
  await ask(first.page, "À quoi servira cet achat au quotidien ?");
  await expect(first.page.getByText("Enregistré", { exact: false }).first()).toBeAttached();
  await first.page.context().close();

  const { page } = await Person.signIn(browser, "collegue");
  await page.goto("/assistant");
  await page.getByRole("button", { name: "Reprendre un dossier" }).click();
  await page.getByRole("button", { name: /^Location de deux véhicules/ }).first().click();
  await ask(page, "À quoi servira cet achat au quotidien ?");
  await page.getByRole("button", { name: "Modifier : Quantités et sites" }).click();
  await page.getByLabel("Que comptez-vous ?").fill("véhicules");
  await page.getByLabel("Site ou service").fill("Rabat");
  await page.getByLabel("Quantité", { exact: true }).fill("2");
  await confirm(page);
  await ask(page, "À quoi servira cet achat au quotidien ?");
  await expect(page.getByRole("region", { name: "Vos réponses" })).toContainText("2 véhicules");
});

test("an outage while typing loses nothing", async ({ browser }) => {
  const { page } = await Person.signIn(browser, "cumul");
  await page.goto("/assistant");
  await page.getByLabel("Objet du marché").fill("Remplacer les imprimantes");
  await page.route("**/procurement/**", (route) => route.abort());
  await confirm(page);
  await expect(page.getByRole("alert")).toContainText("gardées dans ce navigateur");
  await page.getByLabel("Que comptez-vous ?").fill("imprimantes");
  await page.reload();
  await expect(page.getByLabel("Que comptez-vous ?")).toHaveValue("imprimantes");
  await expect(page.getByRole("region", { name: "Vos réponses" })).toContainText("Remplacer les imprimantes");
  await page.unroute("**/procurement/**");
  await page.getByRole("button", { name: "Réessayer" }).first().click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.getByLabel("Que comptez-vous ?")).toHaveValue("imprimantes");
  await expect(page.getByText(/^AO-\d{4}-\d{3}$/).first()).toBeVisible();
});

for (const height of [820, 950]) {
  test(`no question brings a scroll bar in a window of 1920x${height}`, async ({ browser }) => {
    const { page } = await Person.signIn(browser, "collegue");
    await page.setViewportSize({ width: 1920, height });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/assistant");
    const questions = [
      "Que voulez-vous acheter, et pour qui ?",
      "Combien, et pour quels sites ?",
      "À quoi servira cet achat au quotidien ?",
      "Quelles protections faut-il exiger ?",
      "Quel est votre budget maximal ?",
      "Pour quand en avez-vous besoin ?",
      "Qu'est-ce qui compte le plus pour vous ?",
      "Qu'est-ce qui vous inquiète le plus ?"
    ];
    for (const [index, question] of questions.entries()) {
      await ask(page, question);
      const bars = await page.locator(".talk, .answer").evaluateAll((areas) =>
        areas.flatMap((area) => [
          ...(area.scrollWidth > area.clientWidth ? [`${area.className}: horizontal`] : []),
          ...(area.scrollHeight > area.clientHeight ? [`${area.className}: vertical`] : [])
        ])
      );
      expect(bars, question).toEqual([]);
      if (index === 0) {
        await page.getByLabel("Objet du marché").fill("Remplacer les écrans");
        await confirm(page);
      } else await page.getByRole("button", { name: "Je ne sais pas encore" }).click();
    }
  });
}
