beforeAll(() => {
  require("../../app/assets/javascripts/templateBranding.js");
});

afterAll(() => {
  require("./support/teardown.js");
});

afterEach(() => {
  document.body.innerHTML = "";
});

test("header and footer previews follow their selections independently", () => {
  document.body.innerHTML = `
    <form data-module="template-branding">
      <select name="header">
        <option value="gc_en">English first</option>
        <option value="custom-logo" selected>Custom logo</option>
        <option value="none">No header</option>
      </select>
      <input type="radio" name="footer_type" value="wordmark" checked>
      <input type="radio" name="footer_type" value="none">
      <div data-header-preview="gc_en"></div>
      <div data-header-preview="custom-logo"></div>
      <div data-header-preview="none"></div>
      <div data-footer-preview="wordmark"></div>
      <div data-footer-preview="none"></div>
    </form>`;
  window.GOVUK.modules.start();
  const form = document.querySelector("form");
  const visibleHeader = () =>
    [...form.querySelectorAll("[data-header-preview]")]
      .filter((p) => !p.hidden)
      .map((p) => p.dataset.headerPreview);
  const visibleFooter = () =>
    [...form.querySelectorAll("[data-footer-preview]")]
      .filter((p) => !p.hidden)
      .map((p) => p.dataset.footerPreview);

  expect(visibleHeader()).toEqual(["custom-logo"]);
  expect(visibleFooter()).toEqual(["wordmark"]);

  const header = form.querySelector("select");
  header.value = "none";
  header.dispatchEvent(new Event("change", { bubbles: true }));
  expect(visibleHeader()).toEqual(["none"]);
  expect(visibleFooter()).toEqual(["wordmark"]);

  const empty = form.querySelector('[value="none"][type="radio"]');
  empty.checked = true;
  empty.dispatchEvent(new Event("change", { bubbles: true }));
  expect(visibleHeader()).toEqual(["none"]);
  expect(visibleFooter()).toEqual(["none"]);
});

test("preview follows a radio header selection", () => {
  document.body.innerHTML = `
    <form data-module="template-branding">
      <input type="radio" name="header" value="gc_en" checked>
      <input type="radio" name="header" value="gc_fr">
      <input type="radio" name="footer_type" value="wordmark" checked>
      <div data-header-preview="gc_en"></div>
      <div data-header-preview="gc_fr"></div>
    </form>`;
  window.GOVUK.modules.start();
  const [en, fr] = document.querySelectorAll("[data-header-preview]");
  expect([en.hidden, fr.hidden]).toEqual([false, true]);

  const french = document.querySelector('[value="gc_fr"]');
  french.checked = true;
  french.dispatchEvent(new Event("change", { bubbles: true }));
  expect([en.hidden, fr.hidden]).toEqual([true, false]);
});
