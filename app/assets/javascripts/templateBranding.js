(function (Modules) {
  "use strict";

  Modules.TemplateBranding = function () {
    this.start = (component) => {
      const form = component[0];
      const update = () => {
        // Keep the compact header and footer samples in sync with their selections.
        const header = (
          form.querySelector('input[name="header"]:checked') ||
          form.querySelector('select[name="header"]')
        ).value;
        const footer = form.querySelector('[name="footer_type"]:checked');
        form.querySelectorAll("[data-header-preview]").forEach((preview) => {
          preview.hidden = preview.dataset.headerPreview !== header;
        });
        form.querySelectorAll("[data-footer-preview]").forEach((preview) => {
          preview.hidden =
            !footer || preview.dataset.footerPreview !== footer.value;
        });
      };
      form.addEventListener("change", update);
      // Apply the saved selections on initial page load.
      update();
    };
  };
})(window.GOVUK.Modules);
