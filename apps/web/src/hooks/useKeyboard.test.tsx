import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it } from "vitest";

import { KeyboardShortcutsDialog } from "./useKeyboard";

function Page() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Help
      </button>
      <KeyboardShortcutsDialog isOpen={open} onClose={() => setOpen(false)} />
    </>
  );
}

it("moves focus into the dialog, closes on Escape and returns focus", async () => {
  const user = userEvent.setup();
  render(<Page />);
  const opener = screen.getByRole("button", { name: "Help" });
  await user.click(opener);

  const dialog = await screen.findByRole("dialog", {
    name: "Keyboard Shortcuts",
  });
  await waitFor(() => expect(dialog).toContainElement(document.activeElement as HTMLElement));

  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(opener).toHaveFocus());
});
