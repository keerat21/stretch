import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";

const RECEIPT = { public_id: "stretch/1/abc", version: 5, signature: "sig" };

// Stands in for the request to Cloudinary. Each test decides how it ends.
class FakeUpload {
  static all: FakeUpload[] = [];
  upload: { onprogress?: (e: object) => void } = {};
  onload?: () => void;
  onabort?: () => void;
  status = 0;
  responseText = "";
  url = "";
  form?: FormData;
  constructor() { FakeUpload.all.push(this); }
  open(_method: string, url: string) { this.url = url; }
  send(form: FormData) { this.form = form; }
  abort() { this.onabort?.(); }
  finish(status: number, reply: object) {
    this.status = status;
    this.responseText = JSON.stringify(reply);
    this.onload?.();
  }
}

let posted: unknown[];
let feeds: string[];
let videosStatus: number;

beforeEach(() => {
  FakeUpload.all = [];
  posted = [];
  feeds = [];
  videosStatus = 201;
  vi.stubGlobal("XMLHttpRequest", FakeUpload);
  vi.stubGlobal("fetch", async (url: string, options?: RequestInit) => {
    if (url === "/api/me")
      return new Response(JSON.stringify({ id: 1, username: "keerat", balance: 10 }));
    if (url === "/api/uploads")
      return new Response(JSON.stringify({ url: "https://cloud/upload", fields: { signature: "ok" } }));
    if (url === "/api/videos") {
      posted.push(JSON.parse(String(options!.body)));
      return new Response("{}", { status: videosStatus });
    }
    feeds.push(url);
    return new Response("[]");
  });
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const send = () => fireEvent.submit(screen.getByLabelText("Title").closest("form")!);

async function startUpload() {
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Post" }));
  const file = new File(["video"], "robot.mp4", { type: "video/mp4" });
  fireEvent.change(screen.getByLabelText(/^Video/), { target: { files: [file] } });
  fireEvent.change(screen.getByLabelText("Title"), { target: { value: "My robot" } });
  send();
  await waitFor(() => expect(FakeUpload.all[0]?.form).toBeTruthy());
  return FakeUpload.all[0];
}

test("uploads to Cloudinary, posts the receipt, then opens the New tab", async () => {
  const upload = await startUpload();
  expect(upload.url).toBe("https://cloud/upload");
  expect(upload.form!.get("signature")).toBe("ok");
  upload.upload.onprogress!({ lengthComputable: true, loaded: 1, total: 4 });
  expect(await screen.findByText("Uploading 25%")).toBeTruthy();
  upload.finish(200, { ...RECEIPT, extra: "ignored" });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(posted).toEqual([{ title: "My robot", ...RECEIPT }]);
  await waitFor(() => expect(feeds.at(-1)).toBe("/api/feed?tab=new"));
});

test("a refused file shows Cloudinary's reason and posts nothing", async () => {
  (await startUpload()).finish(400, { error: { message: "Unsupported video format" } });
  expect((await screen.findByRole("alert")).textContent).toBe("Unsupported video format");
  expect(posted).toEqual([]);
});

test("setup errors are not shown to the user", async () => {
  (await startUpload()).finish(401, { error: { message: "Invalid Signature abc" } });
  expect((await screen.findByRole("alert")).textContent).toBe("The upload failed. Try again.");
});

test("trying again after posting fails does not upload the file twice", async () => {
  videosStatus = 500;
  (await startUpload()).finish(200, RECEIPT);
  await screen.findByRole("alert");
  videosStatus = 201;
  send();
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(posted.length).toBe(2);
  expect(FakeUpload.all.length).toBe(1);
});

test("cancelling stops the upload and posts nothing", async () => {
  const upload = await startUpload();
  const abort = vi.spyOn(upload, "abort");
  fireEvent.click(await screen.findByText("Cancel upload"));
  expect(abort).toHaveBeenCalled();
  upload.finish(200, RECEIPT); // even if the reply was already on its way
  await new Promise((r) => setTimeout(r, 20));
  expect(posted).toEqual([]);
});
