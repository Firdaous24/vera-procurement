import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PriorityBadge } from "./PriorityBadge";
import { StatusBadge } from "./StatusBadge";

describe("badges", () => {
  it("renders status and priority labels", () => {
    render(
      <>
        <StatusBadge value="pending_validation" />
        <PriorityBadge value="critical" />
      </>
    );

    expect(screen.getByText("pending validation")).toBeInTheDocument();
    expect(screen.getByText("critical")).toBeInTheDocument();
  });
});
