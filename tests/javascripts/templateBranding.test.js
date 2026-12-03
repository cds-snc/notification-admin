beforeAll(() => {
  require("../../app/assets/javascripts/templateBranding.js");
});

afterAll(() => {
  require("./support/teardown.js");
});

afterEach(() => {
  document.body.innerHTML = "";
});

test("preview shows the combination of the selected header and footer", () => {
  const combos = [];
  ["gc_en", "custom-logo", "none"].forEach((h) =>
    ["wordmark", "none"].forEach((f) =>
      combos.push(
        `<div data-preview-header="${h}" data-preview-footer="${f}"></div>`,
      ),
    ),
  );
  document.body.innerHTML = `
    <form data-module="template-branding">
      <select name="header">
        <option value="gc_en">English first</option>
        <option value="custom-logo" selected>Custom logo</option>
        <option value="none">No header</option>
      </select>
      <input type="radio" name="footer_type" value="wordmark" checked>
      <input type="radio" name="footer_type" value="none">
      ${combos.join("")}
    </form>`;
  window.GOVUK.modules.start();
  const form = document.querySelector("form");
  const visible = () =>
    [...form.querySelectorAll("[data-preview-header]")]
      .filter((p) => !p.hidden)
      .map((p) => `${p.dataset.previewHeader}/${p.dataset.previewFooter}`);

  expect(visible()).toEqual(["custom-logo/wordmark"]);

  const header = form.querySelector("select");
  header.value = "none";
  header.dispatchEvent(new Event("change", { bubbles: true }));
  expect(visible()).toEqual(["none/wordmark"]);

  const empty = form.querySelector('[value="none"][type="radio"]');
  empty.checked = true;
  empty.dispatchEvent(new Event("change", { bubbles: true }));
  expect(visible()).toEqual(["none/none"]);
});

test("preview follows a radio header selection", () => {
  document.body.innerHTML = `
    <form data-module="template-branding">
      <input type="radio" name="header" value="gc_en" checked>
      <input type="radio" name="header" value="gc_fr">
      <input type="radio" name="footer_type" value="wordmark" checked>
      <div data-preview-header="gc_en" data-preview-footer="wordmark"></div>
      <div data-preview-header="gc_fr" data-preview-footer="wordmark"></div>
    </form>`;
  window.GOVUK.modules.start();
  const [en, fr] = document.querySelectorAll("[data-preview-header]");
  expect([en.hidden, fr.hidden]).toEqual([false, true]);

  const french = document.querySelector('[value="gc_fr"]');
  french.checked = true;
  french.dispatchEvent(new Event("change", { bubbles: true }));
  expect([en.hidden, fr.hidden]).toEqual([true, false]);
});
