type Listener = (message: string) => void;

let listener: Listener | null = null;

/** Show a short message at the bottom of the screen. */
export function showMessage(message: string): void {
  listener?.(message);
}

export function onMessage(next: Listener | null): void {
  listener = next;
}
