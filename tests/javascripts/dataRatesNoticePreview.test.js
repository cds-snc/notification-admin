const {
  initDataRatesNoticePreview,
} = require("../../app/assets/javascripts/dataRatesNoticePreview.js");

function buildDOM() {
  document.body.innerHTML = `
    <select id="data_rates_notice" name="data_rates_notice">
      <option value="en_fr" data-notice-text="Data rates apply. Frais de données s'appliquent.">Bilingual</option>
      <option value="en" data-notice-text="Data rates apply.">English</option>
      <option value="none" data-notice-text="" selected>No data rates note</option>
    </select>
    <div id="data-rates-notice-preview">
      <div class="sms-message-wrapper">Hello <mark class="placeholder">((name))</mark></div>
    </div>
  `;
}

describe("dataRatesNoticePreview", () => {
  beforeEach(() => {
    buildDOM();
    initDataRatesNoticePreview();
  });

  test("hides notice when 'none' is selected initially", () => {
    const noteSpan = document.getElementById("data-rates-notice-preview-note");
    expect(noteSpan.hidden).toBe(true);
    expect(noteSpan.textContent).toBe("");
  });

  test("appends selected data rates notice inside .sms-message-wrapper on change", () => {
    const select = document.getElementById("data_rates_notice");
    const noteSpan = document.getElementById("data-rates-notice-preview-note");

    select.value = "en";
    select.dispatchEvent(new Event("change"));

    expect(noteSpan.hidden).toBe(false);
    expect(noteSpan.innerHTML).toBe("<br><br>Data rates apply.");

    select.value = "en_fr";
    select.dispatchEvent(new Event("change"));

    expect(noteSpan.hidden).toBe(false);
    expect(noteSpan.innerHTML).toBe(
      "<br><br>Data rates apply. Frais de données s'appliquent."
    );
  });

  test("clears and hides notice when switching back to 'none'", () => {
    const select = document.getElementById("data_rates_notice");
    const noteSpan = document.getElementById("data-rates-notice-preview-note");

    select.value = "en";
    select.dispatchEvent(new Event("change"));
    expect(noteSpan.hidden).toBe(false);

    select.value = "none";
    select.dispatchEvent(new Event("change"));
    expect(noteSpan.hidden).toBe(true);
    expect(noteSpan.textContent).toBe("");
  });
});
