import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { aiGenerationJobFixture, specificationFixture, specificationRunFixture } from "../../test/mockApi";
import { render } from "../../test/render";
import type { AIGenerationJob, AISpecificationRun } from "../../types/api";
import { SpecificationPanel } from "./SpecificationPanel";
import { useSpecification } from "./useSpecification";

const running: AIGenerationJob = {
  ...aiGenerationJobFixture,
  status: "running",
  current_section: "scope",
  completed_sections: 1,
  total_sections: 2,
  completed_at: null,
  sections: [
    { section_type: "context", title: "Contexte" },
    { section_type: "scope", title: "Périmètre" }
  ]
};

function version(number: number, text: string, changes: Partial<AISpecificationRun["specification"]> = {}): AISpecificationRun {
  const section = specificationFixture.sections[0];
  return {
    ...specificationRunFixture,
    generation_id: `GEN-${number}`,
    version_number: number,
    status: number === 1 ? "superseded" : "generated",
    specification: {
      ...specificationFixture,
      sections: [
        {
          ...section,
          paragraphs: [{ ...section.paragraphs[0], text, origin: "answers", needs_review: number === 1 }]
        }
      ],
      ...changes
    }
  };
}

let server: { job: AIGenerationJob | null; versions: AISpecificationRun[]; offline: boolean; requests: string[]; validation: unknown };

beforeEach(() => {
  server = { job: null, versions: [], offline: false, requests: [], validation: { validation_id: "V-1", status: "pending", decision: null } };
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input).replace(/^.*\/ai\//, "");
    const method = init?.method ?? "GET";
    server.requests.push(`${method} ${path} ${init?.body ?? ""}`.trim());
    if (server.offline) throw new TypeError("Failed to fetch");
    if (path === "generations") return reply({ job: server.job });
    if (path.endsWith("/retry")) return reply((server.job = { ...running, status: "queued" }));
    if (path.endsWith("/cancel")) return reply((server.job = { ...running, status: "cancelled" }));
    if (path.startsWith("generations/")) return reply(server.job);
    if (path.startsWith("specifications?")) return reply({ specifications: server.versions });
    if (path.endsWith("/submit")) {
      server.versions[0] = { ...server.versions[0], status: "submitted", validation_id: "V-1" };
      return reply(server.versions[0]);
    }
    if (path.endsWith("/validation/V-1")) return reply(server.validation);
    if (path.endsWith("/revisions")) {
      const { changes } = JSON.parse(String(init?.body)) as { changes: Array<{ text?: string }> };
      server.versions = [version(2, changes[0].text ?? "Repris"), ...server.versions];
      return reply(server.versions[0]);
    }
    return reply(server.versions.find((item) => path === `specifications/${item.generation_id}`));
  }) as typeof fetch;
});

afterEach(() => vi.useRealTimers());

function reply(data: unknown): Response {
  return { ok: true, status: 200, json: async () => ({ status: "ok", data }) } as Response;
}

function Harness({ revision = 2 }: { revision?: number }) {
  return <SpecificationPanel specification={useSpecification("SESSION-BACKEND")} sessionRevision={revision} />;
}

describe("SpecificationPanel", () => {
  it("shows the progress after a reload, survives a lost connection, then shows the text", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    server.job = running;
    render(<Harness />);

    expect(await screen.findByText("1 of 2 sections written.")).toBeInTheDocument();
    expect(screen.getByText("Périmètre").closest("li")).toHaveTextContent("Writing");

    server.offline = true;
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText(/connection lost/i)).toBeInTheDocument();

    server.offline = false;
    server.job = { ...running, status: "completed" };
    server.versions = [version(1, "Texte terminé.")];
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText("Texte terminé.")).toBeInTheDocument();
    expect(screen.queryByText(/sections written/i)).not.toBeInTheDocument();
  });

  it("lets the user continue a writing stopped by the server", async () => {
    server.job = { ...running, status: "interrupted" };
    render(<Harness />);

    expect(await screen.findByText(/interrupted because the server stopped/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Continue writing" }));

    expect(await screen.findByText("Writing the specification")).toBeInTheDocument();
    expect(server.requests).toContain("POST generations/JOB-AI-001/retry");
  });

  it("cancels a writing", async () => {
    server.job = running;
    render(<Harness />);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    expect(await screen.findByText("The writing was cancelled.")).toBeInTheDocument();
  });

  it("marks a copied passage, and a correction creates a version without losing the previous one", async () => {
    server.job = aiGenerationJobFixture;
    server.versions = [version(1, "Réponse copiée")];
    render(<Harness />);

    expect(await screen.findByText(/non rédigé par l'IA/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Correct" }));
    fireEvent.change(screen.getByLabelText("Corrected passage"), { target: { value: "Texte corrigé" } });
    fireEvent.click(screen.getByRole("button", { name: "Save as new version" }));

    const article = () => within(screen.getByRole("article"));
    await waitFor(() => expect(article().getByText("Texte corrigé")).toBeInTheDocument());
    expect(screen.queryByText(/non rédigé par l'IA/)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Version"), { target: { value: "GEN-1" } });
    await waitFor(() => expect(article().getByText("Réponse copiée")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Correct" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /save as tender/i })).toBeDisabled();
  });

  it("asks before removing a passage", async () => {
    server.versions = [version(1, "Texte")];
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<Harness />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove" }));

    expect(confirm).toHaveBeenCalled();
    expect(server.requests.some((request) => request.includes("revisions"))).toBe(false);
    confirm.mockRestore();
  });

  it("says when the answers changed after the writing", async () => {
    server.versions = [version(2, "Texte")];
    render(<Harness revision={5} />);

    expect(await screen.findByText(/your answers changed after this version/i)).toBeInTheDocument();
  });

  it("asks for the approval of a version, then freezes it", async () => {
    server.versions = [version(2, "Texte relu.")];
    render(<Harness />);
    fireEvent.click(await screen.findByRole("button", { name: "Request approval" }));
    expect(await screen.findByText(/waiting for a validator/i)).toBeInTheDocument();
    expect(server.requests).toContain("POST specifications/GEN-2/submit {}");
    expect(screen.queryByRole("button", { name: "Correct" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request approval" })).not.toBeInTheDocument();
  });

  it("shows why changes are requested and lets the buyer correct the text", async () => {
    server.versions = [{ ...version(2, "Texte soumis."), status: "changes_requested", validation_id: "V-1" }];
    server.validation = {
      validation_id: "V-1",
      status: "changes_requested",
      decision: { status: "changes_requested", decided_by_name: "Nadia", comments: "Précisez la garantie." }
    };
    render(<Harness />);
    expect(await screen.findByText(/Précisez la garantie/)).toHaveTextContent("Changes requested by Nadia");
    expect(screen.getByRole("button", { name: "Correct" })).toBeEnabled();
  });

  it("does not submit a version that still holds passages to review", async () => {
    server.versions = [{ ...version(1, "À relire."), status: "generated" }];
    render(<Harness />);
    expect(await screen.findByRole("button", { name: "Request approval" })).toBeDisabled();
  });
});
