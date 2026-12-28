import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";

// A tiny pretend server: it remembers whether someone is logged in.
let loggedIn: boolean;
let refusal: { status: number; detail: unknown } | null;
let sent: { path: string; body: unknown }[];

beforeEach(() => {
  loggedIn = false;
  refusal = null;
  sent = [];
  vi.stubGlobal("fetch", async (url: string, options?: RequestInit) => {
    const path = url.replace("/api", "");
    if (options?.method === "POST") {
      sent.push({ path, body: options.body && JSON.parse(String(options.body)) });
      if (refusal) {
        return new Response(JSON.stringify({ detail: refusal.detail }), { status: refusal.status });
      }
      loggedIn = path !== "/logout";
      return new Response(loggedIn ? "{}" : null, { status: loggedIn ? 200 : 204 });
    }
    if (path === "/me") {
      return loggedIn
        ? new Response(JSON.stringify({ id: 1, username: "keerat", balance: 10 }))
        : new Response("{}", { status: 401 });
    }
    return new Response("[]"); // the feed
  });
  // The test browser may not support real dialogs.
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function openForm() {
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Log in" }));
}

function fillInAndSend() {
  fireEvent.change(screen.getByLabelText(/Username/), { target: { value: "keerat" } });
  fireEvent.change(screen.getByLabelText(/Password/), { target: { value: "correct horse" } });
  fireEvent.submit(screen.getByLabelText(/Username/).closest("form")!);
}

test("logging in closes the form and shows your coins", async () => {
  await openForm();
  fillInAndSend();
  expect(await screen.findByLabelText("10 coins in your wallet")).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(sent).toEqual([
    { path: "/login", body: { username: "keerat", password: "correct horse" } },
  ]);
});

test("a new person can sign up", async () => {
  await openForm();
  fireEvent.click(screen.getByText("I'm new here"));
  fillInAndSend();
  expect(await screen.findByText("Log out")).toBeTruthy();
  expect(sent[0].path).toBe("/signup");
});

test("a refused login says why and lets you try again", async () => {
  refusal = { status: 401, detail: "wrong username or password" };
  await openForm();
  fillInAndSend();
  expect((await screen.findByRole("alert")).textContent).toBe("wrong username or password");
  refusal = null;
  fillInAndSend();
  expect(await screen.findByText("Log out")).toBeTruthy();
});

test("a validation error never shows raw data", async () => {
  refusal = { status: 422, detail: [{ msg: "internal wording", input: "secret" }] };
  await openForm();
  fillInAndSend();
  expect((await screen.findByRole("alert")).textContent).toBe("Something went wrong. Try again.");
});

test("someone already logged in can log out", async () => {
  loggedIn = true;
  render(<App />);
  fireEvent.click(await screen.findByText("Log out"));
  expect(await screen.findByRole("button", { name: "Log in" })).toBeTruthy();
});

test("a failed log out does not pretend it worked", async () => {
  loggedIn = true;
  refusal = { status: 500, detail: null };
  render(<App />);
  fireEvent.click(await screen.findByText("Log out"));
  await new Promise((r) => setTimeout(r, 20));
  expect(screen.getByText("Log out")).toBeTruthy();
});
