import { cleanup, render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, expect, it } from "vitest";
import { lazyPage } from "./lazyPage";

afterEach(cleanup);

const Hello = ({ name }: { name: string }) => <p>Hello {name}</p>;
const show = (Page: ReturnType<typeof lazyPage<typeof Hello>>) =>
  render(
    <Suspense fallback={<p>Loading</p>}>
      <Page name="Asha" />
    </Suspense>
  );

it("shows the loader only while the page's file is still on its way", async () => {
  const Page = lazyPage(async () => ({ default: Hello }));
  show(Page);
  expect(screen.queryByText("Loading")).not.toBeNull();
  expect(await screen.findByText("Hello Asha")).not.toBeNull();
});

it("shows a page whose file is here at once", async () => {
  const Page = lazyPage(async () => ({ default: Hello }));
  await Page.loadFile();
  show(Page);
  expect(screen.queryByText("Loading")).toBeNull();
  expect(screen.queryByText("Hello Asha")).not.toBeNull();
});
