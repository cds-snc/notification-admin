(function (Modules) {
  "use strict";

  Modules.TemplateBranding = function () {
    this.start = (component) => {
      const form = component[0];
      const update = () => {
        const header = (
          form.querySelector('input[name="header"]:checked') ||
          form.querySelector('select[name="header"]')
        ).value;
        const footer = form.querySelector('[name="footer_type"]:checked');
        form.querySelectorAll("[data-preview-header]").forEach((preview) => {
          preview.hidden =
            preview.dataset.previewHeader !== header ||
            !footer ||
            preview.dataset.previewFooter !== footer.value;
        });
      };
      form.addEventListener("change", update);
      update();
    };
  };
})(window.GOVUK.Modules);
