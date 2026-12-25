import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { onMessage } from "../design/toastStore";
import { render } from "../test/render";
import type { Reminder } from "../types/api";
import { Reminders } from "./Reminders";

const reminder = (id: string, late = false): Reminder => ({
  action_id: id,
  action_type: "review_requested_changes",
  tender_reference: `AO-${id}`,
  title: `Dossier ${id}`,
  validation_id: "V-1",
  due_at: late ? "2020-01-01T00:00:00Z" : new Date(Date.now() + 3_600_000).toISOString(),
  late
});
let reminders: Reminder[] | null;

beforeEach(() => {
  reminders = [];
  globalThis.fetch = vi.fn(async () =>
    reminders
      ? ({
          ok: true,
          status: 200,
          json: async () => ({ status: "ok", data: { reminders, late_count: (reminders ?? []).filter((item) => item.late).length } })
        } as Response)
      : ({ ok: false, status: 500, json: async () => ({ detail: "down" }) } as Response)
  ) as typeof fetch;
});
afterEach(() => onMessage(null));

const show = () =>
  render(
    <MemoryRouter>
      <Reminders />
    </MemoryRouter>
  );

describe("Reminders", () => {
  it("counts what is due, and leads to the action", async () => {
    reminders = [reminder("1", true), reminder("2")];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Rappels : 2, dont 1 en retard" }));
    expect(screen.getByRole("link", { name: /Dossier 1/ })).toHaveAttribute("href", "/admin/actions/1");
    expect(screen.getByRole("link", { name: /Dossier 2/ })).toBeInTheDocument();
  });

  it("announces a reminder that appears while the page is open", async () => {
    const said = vi.fn();
    onMessage(said);
    show();
    await screen.findByRole("button", { name: "Rappels : aucun" });
    reminders = [reminder("7")];
    await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() => expect(said).toHaveBeenCalledWith(expect.stringContaining("AO-7")));
    expect(said).toHaveBeenCalledTimes(1);
  });

  it("never says that nothing is due when it could not be read", async () => {
    reminders = null;
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Rappels indisponibles" }));
    expect(screen.queryByText(/Rien n'arrive/)).not.toBeInTheDocument();
  });
});
