import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Citation } from "../api";
import { sourceUrl } from "../api";
import { Answer } from "./Answer";

const citation: Citation = {
  chunk_id: "DOC-000001@v1#c0003",
  doc_id: "DOC-000001",
  title: "Rapture",
  section: "¡Y la trompeta!",
  locator: { kind: "pages", pages: [35] },
  verification: "verified",
  quote: "176 El próximo Rapto…",
};

describe("Answer", () => {
  it("convierte citas en chips que abren el original en la página", () => {
    const onOpen = vi.fn();
    render(
      <Answer
        text="El rapto es para la Novia [DOC-000001@v1#c0003] y algo inventado [DOC-000009@v1#c0001]."
        citations={[citation]}
        unsupported={["DOC-000009@v1#c0001"]}
        onOpen={onOpen}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "1" }));
    expect(onOpen).toHaveBeenCalledWith(
      expect.objectContaining({ docId: "DOC-000001", locator: { kind: "pages", pages: [35] } }),
    );
    expect(screen.getByTitle(/no respaldada/)).toHaveProperty("textContent", "?");
  });

  it("construye la URL del original con #page", () => {
    expect(sourceUrl("DOC-000001", citation.locator)).toBe("/api/v1/documents/DOC-000001/source#page=35");
    expect(sourceUrl("DOC-000002", { kind: "sheets", sheets: ["Ventas"] })).toBe(
      "/api/v1/documents/DOC-000002/source",
    );
  });
});
