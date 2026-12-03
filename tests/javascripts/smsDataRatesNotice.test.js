function buildDOM(content, selected = "none") {
  document.body.innerHTML = `
    <input type="hidden" id="template_content" value="${content}">
    <select id="data_rates_notice">
      <option value="both">Data rates apply. Frais de données s'appliquent.</option>
      <option value="en">Data rates apply.</option>
      <option value="fr">Frais de données s'appliquent.</option>
      <option value="none">No data rates note</option>
    </select>`;
  document.getElementById("data_rates_notice").value = selected;
}

function loadScript() {
  jest.isolateModules(() => {
    require("../../app/assets/javascripts/smsDataRatesNotice.js");
  });
}

const optionValues = () =>
  Array.from(document.querySelectorAll("#data_rates_notice option")).map((o) => o.value);

describe("SMS data rates note", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  test("offers the none option when content has no full URL", () => {
    buildDOM("Hello ((link))");
    loadScript();

    expect(optionValues()).toContain("none");
    expect(document.getElementById("data_rates_notice").value).toBe("none");
  });

  test("removes the none option and selects the default when a full URL is added", () => {
    buildDOM("Hello");
    loadScript();

    const content = document.getElementById("template_content");
    content.value = "Go to https://canada.ca";
    content.dispatchEvent(new Event("change"));

    expect(optionValues()).not.toContain("none");
    expect(document.getElementById("data_rates_notice").value).toBe("both");
  });

  test("restores the none option when the URL is removed", () => {
    buildDOM("Go to https://canada.ca", "en");
    loadScript();

    const content = document.getElementById("template_content");
    content.value = "Go to canada.ca";
    content.dispatchEvent(new Event("change"));

    expect(optionValues()).toContain("none");
    expect(document.getElementById("data_rates_notice").value).toBe("en");
  });
});
