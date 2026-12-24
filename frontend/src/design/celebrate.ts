export function reducedMotion(): boolean {
  return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

/** A few sparks around an element. Only call it once the server has confirmed. */
export function celebrate(element: Element | null | undefined, count = 12, distance = 60): void {
  if (!element || reducedMotion() || !("animate" in element)) return;
  const box = element.getBoundingClientRect();
  if (!box.width || box.bottom < 0 || box.top > window.innerHeight) return;
  const colors = ["#5B3FD1", "#9B7BE8", "#38BDF8", "#7DD3FC"];
  for (let index = 0; index < count; index += 1) {
    const spark = document.createElement("i");
    const size = 5 + (index % 3) * 3;
    const angle = (index / count) * 2 * Math.PI;
    const reach = distance * (0.7 + (index % 3) * 0.2);
    const at = (factor: number) =>
      `translate(${Math.cos(angle) * reach * factor}px, ${Math.sin(angle) * reach * factor}px)`;
    spark.className = "spark";
    spark.style.cssText =
      `left:${box.x + box.width / 2 - size / 2}px;top:${box.y + box.height / 2 - size / 2}px;` +
      `width:${size}px;height:${size}px;background:${colors[index % 4]}`;
    document.body.append(spark);
    spark.animate(
      [
        { transform: "scale(.3)" },
        { transform: `${at(1)} scale(1)`, offset: 0.7 },
        { transform: `${at(1.1)} scale(0)` }
      ],
      { duration: 400, easing: "cubic-bezier(.1,.7,.3,1)" }
    ).onfinish = () => spark.remove();
  }
}
