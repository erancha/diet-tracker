import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { AppHeading } from "./AppHeading";
import { APP_TITLE } from "../appTitle";

describe("AppHeading", () => {
  it("names the app with the bare title, leaving the build line to the landing page", () => {
    render(<AppHeading />);
    expect(screen.getByRole("heading", { name: APP_TITLE })).toBeInTheDocument();
    expect(screen.queryByText(/גירסה/)).not.toBeInTheDocument();
  });
});
