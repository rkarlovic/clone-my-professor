import { render, screen } from "@testing-library/react";
import { citationLabel, withCitations } from "./citations";

const cites = [
  { n: 1, file_name: "7 Identifikacija.pptx", pages: [16] },
  { n: 2, file_name: "Okvir.pdf", pages: [67, 68] },
];

test("labels name the file and every page", () => {
  expect(citationLabel(cites[1])).toBe("Okvir.pdf, str. 67, 68");
  expect(citationLabel({ n: 3, file_name: "a.pdf", pages: [] })).toBe("a.pdf");
});

test("markers become source buttons; unknown numbers are dropped", () => {
  render(<p>{withCitations("Kontinuiran proces [1]. Roditelji [1, 2]; ostalo [9].", cites, "m")}</p>);
  expect(screen.getAllByRole("button", { name: "izvor 1" })).toHaveLength(2);
  expect(screen.getByRole("button", { name: "izvor 2" })).toBeInTheDocument();
  expect(screen.queryByText(/\[9\]/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "izvor 9" })).not.toBeInTheDocument();
});

test("markers in a row form one group, so [2][4] does not read as 24", () => {
  const { container } = render(
    <p>{withCitations("Klasa Object [1][2]. Opet [2] [1].", cites, "m")}</p>,
  );
  const groups = container.querySelectorAll("sup.cite");
  expect(groups).toHaveLength(2);
  expect(groups[0].textContent).toBe("1,2");
  expect(groups[1].textContent).toBe("2,1");
});

test("bold, italics and code are formatted, never parsed as HTML", () => {
  const { container } = render(
    <p>{withCitations("Je **Object** [1], *naslijeđe* i `extends`; 2 * 3 i <b>x</b>.", cites, "m")}</p>,
  );
  expect(container.querySelector("strong")?.textContent).toBe("Object");
  expect(container.querySelector("em")?.textContent).toBe("naslijeđe");
  expect(container.querySelector("code")?.textContent).toBe("extends");
  expect(container.textContent).not.toContain("**");
  expect(container.textContent).toContain("2 * 3");
  expect(container.querySelector("b")).toBeNull();
  expect(screen.getByRole("button", { name: "izvor 1" })).toBeInTheDocument();
});

test("a marker inside bold still becomes a source button", () => {
  const { container } = render(<p>{withCitations("**Object [2]** je korijen.", cites, "m")}</p>);
  expect(container.querySelector("strong button")?.getAttribute("aria-label")).toBe("izvor 2");
});
