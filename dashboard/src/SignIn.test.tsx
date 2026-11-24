import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SignIn } from "./SignIn";

type Update = (event: string, session: { access_token: string } | null) => void;
const stub = vi.hoisted(() => {
  const update: Update = () => undefined;
  return { update, signIn: vi.fn() };
});
vi.mock("./auth", async (original) => ({
  ...(await original<typeof import("./auth")>()),
  auth: {
    onAuthStateChange: (update: typeof stub.update) => {
      stub.update = update;
      return { data: { subscription: { unsubscribe: vi.fn() } } };
    },
    signInWithPassword: stub.signIn,
    getSession: () =>
      Promise.resolve({ data: { session: { access_token: "token" } } }),
  },
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("protects content until the signed session identifies a handler", async () => {
  stub.signIn.mockImplementationOnce(() => {
    stub.update("SIGNED_IN", { access_token: "token" });
    return Promise.resolve({ error: null });
  });
  const fetcher = vi.fn(() =>
    Promise.resolve(Response.json({ name: "Dana Whitfield" })),
  );
  vi.stubGlobal("fetch", fetcher);
  render(
    <SignIn>
      <h1>Workspace</h1>
    </SignIn>,
  );
  expect(screen.getByRole("status")).toBeDefined();
  act(() => {
    stub.update("INITIAL_SESSION", null);
  });
  expect(screen.queryByText("Workspace")).toBeNull();
  fireEvent.change(screen.getByLabelText("Email address"), {
    target: { value: "dana@undercover.example" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "test" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("Workspace")).toBeDefined();
  expect(stub.signIn).toHaveBeenCalledWith({
    email: "dana@undercover.example",
    password: "test",
  });
  act(() => {
    stub.update("SIGNED_OUT", null);
  });
  expect(screen.getByText("UnderCover sign-in")).toBeDefined();
});

it("shows when the backend refuses the session", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve(
        Response.json({ detail: "Unknown handler" }, { status: 403 }),
      ),
    ),
  );
  render(<SignIn>Workspace</SignIn>);
  act(() => {
    stub.update("INITIAL_SESSION", { access_token: "bad" });
  });
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Unknown handler",
  );
});
