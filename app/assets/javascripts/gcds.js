// GC Design System web components (https://design-system.canada.ca/).
// Register only the components in use so unused ones stay out of the bundle.
//
// Wrap <gcds-details> content in a single <div>: GCDS applies !important
// spacing/indent rules to every direct slotted child, which would otherwise
// override Notify's own content styles (margins, list indentation).
import { defineCustomElement as defineGcdsDetails } from "@gcds-core/components/dist/components/gcds-details.js";

// gcds-details renders its toggle as an untyped <button> in its shadow DOM
// (still the case in 1.7.1), which acts as type="submit" and submits any
// enclosing <form>. Cancel that default action; the component's own click
// handler has already run by the time the event bubbles to the document.
function preventDetailsToggleSubmit(event) {
  const toggle = event.composedPath()[0];
  if (
    toggle instanceof HTMLButtonElement &&
    !toggle.hasAttribute("type") &&
    toggle.getRootNode().host?.localName === "gcds-details"
  ) {
    event.preventDefault();
  }
}

export default function defineGcdsComponents() {
  defineGcdsDetails();
  document.addEventListener("click", preventDetailsToggleSubmit);
}
