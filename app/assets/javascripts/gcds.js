// GC Design System web components (https://design-system.canada.ca/).
// Register only the components in use so unused ones stay out of the bundle.
//
// Wrap <gcds-details> content in a single <div>: GCDS applies !important
// spacing/indent rules to every direct slotted child, which would otherwise
// override Notify's own content styles (margins, list indentation).
import { defineCustomElement as defineGcdsDetails } from "@gcds-core/components/dist/components/gcds-details.js";

export default function defineGcdsComponents() {
  defineGcdsDetails();
}
