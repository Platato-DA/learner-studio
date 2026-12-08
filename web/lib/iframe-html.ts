// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
/** Prepare generated HTML as an offline preview. Only the host bridge can execute. */
import { isRasterDataImage } from "./content-media";

const OMIT_ELEMENTS = new Set([
  "script", "link", "base", "meta", "iframe", "frame", "frameset", "embed",
  "object", "portal", "fencedframe", "template", "foreignobject", "applet",
  "animate", "animatecolor", "animatemotion", "animatetransform", "set",
]);
const RESOURCE_ATTRIBUTES = new Set([
  "action", "archive", "background", "codebase", "data", "dynsrc", "formaction",
  "href", "icon", "lowsrc", "manifest", "ping", "poster", "profile", "src",
  "srcdoc", "srcset", "target", "xlink:href",
]);

function previewMarkup(html: string): string {
  if (typeof document === "undefined") return "";
  // Unlike constructing a document for display, template content is inert:
  // parsing it cannot request images, start iframes, or run model scripts.
  const template = document.createElement("template");
  template.innerHTML = html;
  for (const element of template.content.querySelectorAll("*")) {
    const tag = element.localName.toLowerCase();
    if (OMIT_ELEMENTS.has(tag)) {
      element.remove();
      continue;
    }
    const attributes = Array.from(element.attributes);
    if (
      tag === "button" &&
      !element.hasAttribute("data-prompt") &&
      attributes.some(attribute => attribute.name.toLowerCase().startsWith("on"))
    ) {
      element.setAttribute("disabled", "");
    }
    for (const attribute of attributes) {
      const name = attribute.localName.toLowerCase();
      if (name.startsWith("on") || name === "autofocus") {
        element.removeAttributeNode(attribute);
        continue;
      }
      if (!RESOURCE_ATTRIBUTES.has(name) && attribute.name.toLowerCase() !== "xml:base") continue;
      if (tag === "img" && name === "src" && isRasterDataImage(attribute.value)) continue;
      if (tag === "use" && (name === "href" || name === "xlink:href") && attribute.value.startsWith("#")) continue;
      element.removeAttributeNode(attribute);
    }
  }
  return template.innerHTML;
}

// The sandboxed iframe sends only follow-up text and its measured height via postMessage.
const BRIDGE_SCRIPT = `
(function () {
  window.sendPrompt = function (text) {
    try {
      parent.postMessage({
        type: "dt:visualize-prompt",
        text: String(text || "")
      }, "*");
    } catch (error) {}
  };

  document.addEventListener("click", function (event) {
    var button = event.target.closest && event.target.closest("[data-prompt]");
    var prompt = button && button.getAttribute("data-prompt");
    if (prompt && prompt.trim()) {
      event.preventDefault();
      window.sendPrompt(prompt.trim().slice(0, 2000));
    }
  });

  function reportHeight() {
    try {
      var body = document.body;
      var root = document.documentElement;
      // root.scrollHeight is at least the iframe viewport height. Once the host
      // grows that viewport it becomes a historical floor, so body content is
      // the primary measurement and the root is only a defensive fallback.
      var height = body && body.scrollHeight > 0
        ? body.scrollHeight
        : root.scrollHeight;
      if (!height || !isFinite(height)) height = root.scrollHeight || 0;
      parent.postMessage({
        type: "dt:visualize-height",
        height: height
      }, "*");
    } catch (error) {}
  }

  var scheduledFrame = 0;
  function scheduleHeightReport() {
    if (scheduledFrame) return;
    var run = function () {
      scheduledFrame = 0;
      reportHeight();
    };
    scheduledFrame = typeof requestAnimationFrame === "function"
      ? requestAnimationFrame(run)
      : setTimeout(run, 0);
  }

  function startHeightObservers() {
    try {
      var body = document.body;
      if (body && typeof ResizeObserver !== "undefined") {
        var resizeObserver = new ResizeObserver(scheduleHeightReport);
        resizeObserver.observe(body);
      }
      if (body && typeof MutationObserver !== "undefined") {
        var mutationObserver = new MutationObserver(scheduleHeightReport);
        mutationObserver.observe(body, {
          attributes: true,
          characterData: true,
          childList: true,
          subtree: true
        });
      }
      scheduleHeightReport();
    } catch (error) {
      reportHeight();
    }
  }

  // The bridge runs at the end of the body's markup so it can start measuring immediately.
  if (document.body) {
    startHeightObservers();
  } else {
    document.addEventListener("DOMContentLoaded", startHeightObservers, { once: true });
  }
  window.addEventListener("load", scheduleHeightReport);
})();
`;

export function prepareIframeHtml(html: string): string {
  const nonce = Array.from(globalThis.crypto.getRandomValues(new Uint8Array(16)), byte =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  const policy = [
    "default-src 'none'",
    `script-src 'nonce-${nonce}'`,
    "style-src 'unsafe-inline'",
    "img-src data:",
    "base-uri 'none'",
    "form-action 'none'",
  ].join("; ");
  return `<!doctype html>
<html><head><meta http-equiv="Content-Security-Policy" content="${policy}">
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
</head><body>${previewMarkup(html)}
<script data-dt-bridge nonce="${nonce}">${BRIDGE_SCRIPT}</script>
</body></html>`;
}
