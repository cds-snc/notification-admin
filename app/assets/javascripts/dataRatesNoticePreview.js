(function () {
  "use strict";

  function initDataRatesNoticePreview() {
    var previewContainer = document.getElementById("data-rates-notice-preview");
    var select = document.getElementById("data_rates_notice");
    if (!previewContainer || !select) return;

    var wrapper = previewContainer.querySelector(".sms-message-wrapper");
    if (!wrapper) return;

    var noteSpan = document.getElementById("data-rates-notice-preview-note");
    if (!noteSpan) {
      noteSpan = document.createElement("span");
      noteSpan.id = "data-rates-notice-preview-note";
      wrapper.appendChild(noteSpan);
    }

    function updatePreview() {
      var selectedOption = select.options[select.selectedIndex];
      var noticeText =
        (selectedOption && selectedOption.getAttribute("data-notice-text")) ||
        "";

      noteSpan.textContent = "";
      if (noticeText) {
        noteSpan.appendChild(document.createElement("br"));
        noteSpan.appendChild(document.createElement("br"));
        noteSpan.appendChild(document.createTextNode(noticeText));
        noteSpan.hidden = false;
      } else {
        noteSpan.hidden = true;
      }
    }

    select.addEventListener("change", updatePreview);
    updatePreview();
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { initDataRatesNoticePreview: initDataRatesNoticePreview };
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initDataRatesNoticePreview);
  } else {
    initDataRatesNoticePreview();
  }
})();
