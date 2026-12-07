import { render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import MarkdownRenderer from "@/components/common/MarkdownRenderer";
import { InlineFileCardProvider } from "@/components/common/InlineFileCard";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

it("requires explicit activation for remote Markdown images and keeps local content inline", async () => {
  render(
    <MarkdownRenderer content={[
      "![Remote figure](https://example.invalid/private.png)",
      "![Protocol-relative figure](//example.invalid/tracker.gif)",
      "![Local diagram](/api/workspace/file/chart.png)",
      "![Raster sample](data:image/png;base64,iVBORw0KGgo=)",
    ].join("\n\n")} />,
  );

  expect(await screen.findByRole("link", { name: /Open external image Remote figure/ })).toHaveAttribute(
    "href", "https://example.invalid/private.png",
  );
  expect(screen.getByRole("link", { name: /Protocol-relative figure/ })).toHaveAttribute(
    "rel", "noopener noreferrer",
  );
  expect(screen.getByRole("img", { name: "Local diagram" })).toHaveAttribute(
    "src", "/api/workspace/file/chart.png",
  );
  expect(screen.getByRole("img", { name: "Raster sample" })).toHaveAttribute(
    "src", "data:image/png;base64,iVBORw0KGgo=",
  );
  expect(screen.getAllByRole("img")).toHaveLength(2);
});

it("preserves the local attached image preview and respects disabled images in plain Markdown", async () => {
  const onOpen = vi.fn();
  const image = { type: "image", filename: "chart.png", url: "/api/files/chart.png", generated: true } as const;
  const { rerender } = render(
    <InlineFileCardProvider attachments={[image]} onOpen={onOpen}>
      <MarkdownRenderer content="![Chart](attachment:chart.png)" />
    </InlineFileCardProvider>,
  );
  const open = await screen.findByRole("button", { name: "Open chart.png" });
  expect(screen.getByRole("img", { name: "Chart" })).toHaveAttribute("src", image.url);
  open.click();
  expect(onOpen).toHaveBeenCalledWith(image);

  rerender(<MarkdownRenderer content="![Hidden](https://example.invalid/private.png)" enableImages={false} />);
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.queryByRole("link")).toBeNull();
});

it("drops raw HTML media fallbacks and responsive remote sources", async () => {
  const { container } = render(
    <MarkdownRenderer allowHtml content={[
      '<picture><source srcset="https://example.invalid/responsive.png"><img src="/local.png" srcset="https://example.invalid/alternate.png" alt="Local"></picture>',
      '<video src="https://example.invalid/movie.mp4" poster="https://example.invalid/poster.png" controls></video>',
      '<img src="https://example.invalid/raw.png" alt="Raw figure">',
    ].join("\n\n")} />,
  );

  await screen.findByRole("link", { name: /Open external image Raw figure/ });
  expect(screen.getByRole("img", { name: "Local" })).not.toHaveAttribute("srcset");
  await waitFor(() => expect(container.querySelector("video")).toBeInTheDocument());
  expect(container.querySelector('[src^="https:"], [srcset], [poster^="https:"]')).toBeNull();
});
