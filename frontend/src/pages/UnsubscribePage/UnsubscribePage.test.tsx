import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import UnsubscribePage from "./UnsubscribePage";

const unsubscribeFromReminders = vi.fn();
vi.mock("../../api/reminders", () => ({
  unsubscribeFromReminders: (token: string) => unsubscribeFromReminders(token),
}));

function renderPage() {
  render(
    <MemoryRouter initialEntries={["/unsubscribe/tok-123"]}>
      <Routes>
        <Route path="/unsubscribe/:token" element={<UnsubscribePage />} />
      </Routes>
    </MemoryRouter>
  );
}

const button = () => screen.queryByRole("button", { name: "Turn off reminder emails" });

describe("UnsubscribePage", () => {
  beforeEach(() => {
    unsubscribeFromReminders.mockReset().mockResolvedValue(undefined);
  });

  it("changes nothing until the button is pressed", () => {
    renderPage();
    expect(button()).toBeInTheDocument();
    expect(unsubscribeFromReminders).not.toHaveBeenCalled();
  });

  it("unsubscribes with the token from the link and confirms it", async () => {
    renderPage();
    await userEvent.click(button()!);
    expect(unsubscribeFromReminders).toHaveBeenCalledExactlyOnceWith("tok-123");
    expect(await screen.findByText(/won't get any more reminder emails/)).toBeInTheDocument();
    expect(button()).not.toBeInTheDocument();
  });

  it("says so and lets the person retry if it fails", async () => {
    unsubscribeFromReminders.mockRejectedValueOnce(new Error("nope"));
    renderPage();
    await userEvent.click(button()!);
    expect(await screen.findByText(/That didn't work/)).toBeInTheDocument();
    await userEvent.click(button()!);
    expect(await screen.findByText(/won't get any more reminder emails/)).toBeInTheDocument();
  });
});
