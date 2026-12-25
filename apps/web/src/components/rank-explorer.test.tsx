import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { RankExplorer } from "./rank-explorer";

it("removes unavailable matches and recomputes the first rank for every mask", () => {
  render(<RankExplorer />);
  const status = screen.getByRole("status");
  expect(status).toHaveTextContent("undefined");
  fireEvent.click(screen.getByLabelText("Well coordinate"));
  expect(status).toHaveTextContent("rank 2");
  fireEvent.click(screen.getByLabelText("Plate"));
  expect(status).toHaveTextContent("rank 1");
  fireEvent.click(screen.getByLabelText("Well coordinate"));
  expect(status).toHaveTextContent("rank 1");
  fireEvent.click(screen.getByLabelText("Plate"));
  expect(status).toHaveTextContent("undefined");
});
