import { expect, type Page } from "@playwright/test";

/** Text too pale, controls without a name, movement, or a page wider than the screen. */
export async function problems(page: Page): Promise<string[]> {
  // Loading screens are not judged: wait for the data.
  await expect(page.locator(".skeleton")).toHaveCount(0);
  return page.evaluate(() => {
    const found: string[] = [];
    type Color = [number, number, number, number];
    const canvas = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    const read = (css: string): Color => {
      canvas.clearRect(0, 0, 1, 1);
      canvas.fillStyle = css;
      canvas.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = canvas.getImageData(0, 0, 1, 1).data;
      return [r, g, b, a / 255];
    };
    const over = (top: Color, below: Color): Color =>
      [0, 1, 2].map((i) => top[i] * top[3] + below[i] * (1 - top[3])).concat(1) as Color;
    const light = ([r, g, b]: Color) =>
      [r, g, b]
        .map((value) => value / 255)
        .map((value) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4))
        .reduce((sum, value, i) => sum + value * [0.2126, 0.7152, 0.0722][i], 0);
    const behind = (element: Element | null): Color => {
      const layers: Color[] = [];
      for (let node = element; node; node = node.parentElement) layers.push(read(getComputedStyle(node).backgroundColor));
      return layers.reverse().reduce((below, layer) => over(layer, below), [255, 255, 255, 1] as Color);
    };
    const name = (element: Element) => `${element.tagName}.${element.className} "${element.textContent?.trim().slice(0, 30)}"`;

    const extra = document.documentElement.scrollWidth - window.innerWidth;
    if (extra > 0) found.push(`page ${extra}px too wide`);

    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const seen = new Set<Element>();
    while (walker.nextNode()) {
      const element = walker.currentNode.parentElement!;
      if (!walker.currentNode.textContent?.trim() || seen.has(element)) continue;
      seen.add(element);
      const style = getComputedStyle(element);
      const box = element.getBoundingClientRect();
      if (box.width < 2 || box.height < 2 || !element.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
      if (element.closest(":disabled, .sr, .skip-link, option")) continue;
      const back = behind(element);
      const [a, b] = [light(over(read(style.color), back)), light(back)].sort((x, y) => y - x);
      const ratio = (a + 0.05) / (b + 0.05);
      const size = parseFloat(style.fontSize);
      const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
      if (ratio < (large ? 3 : 4.5)) found.push(`contrast ${ratio.toFixed(1)}: ${name(element)}`);
    }
    for (const control of document.querySelectorAll<HTMLElement>("button, a[href], input, select, textarea")) {
      const labels = "labels" in control ? [...((control as HTMLInputElement).labels ?? [])] : [];
      const text = [control.textContent, control.getAttribute("aria-label"), ...labels.map((label) => label.textContent)];
      if (!text.some((value) => value?.trim())) found.push(`no name: ${name(control)}`);
      const box = control.getBoundingClientRect();
      if (box.width && (box.right > window.innerWidth + 1 || box.left < -1) && !control.closest(".table-scroll, .tabs"))
        found.push(`outside the screen: ${name(control)}`);
    }
    if (document.getAnimations().some((animation) => animation.playState === "running")) found.push("movement");
    return found;
  });
}
