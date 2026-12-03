/**
 * SMS Data Rates Notice
 *
 * Keeps the data rates notice select (#data_rates_notice) on the SMS template
 * edit/add pages in sync with the message content (#template_content):
 * the "none" option is only offered when the content does not contain a full URL.
 * If a URL is added while "none" is selected, the default notice is selected.
 */
(function () {
  "use strict";

  var NONE_VALUE = "none";
  var fullUrlPattern = /https?:\/\/\S/i;

  function containsFullUrl(text) {
    return fullUrlPattern.test(text || "");
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { containsFullUrl: containsFullUrl };
  }

  var select = document.getElementById("data_rates_notice");
  var content = document.getElementById("template_content");
  if (!select || !content) return;

  var noneOption = select.querySelector('option[value="' + NONE_VALUE + '"]');
  if (!noneOption) return;

  function update() {
    var hasUrl = containsFullUrl(content.value);
    var isAttached = noneOption.parentNode === select;

    if (hasUrl && isAttached) {
      var wasSelected = select.value === NONE_VALUE;
      select.removeChild(noneOption);
      if (wasSelected) {
        select.selectedIndex = 0;
        select.dispatchEvent(new Event("change", { bubbles: true }));
      }
    } else if (!hasUrl && !isAttached) {
      select.appendChild(noneOption);
    }
  }

  // The rich text editor syncs to the hidden input with "change" events
  content.addEventListener("input", update);
  content.addEventListener("change", update);
  update();
})();
