(function () {
  "use strict";

  // Generated logos are drawn on an artboard as wide as the email content area
  // (560px) at 3x, so emails can always show them 560px wide without distortion.
  const emailLogoWidth = 560;
  const logoPixelRatio = 3;
  const artboardWidth = emailLogoWidth * logoPixelRatio;

  // <fip-signature> sizes everything in em and exports at 3x. Exporting at 18px
  // per em makes a line of brand text 54px high: a two-line flag signature is
  // optically 108px (36px in emails) and each extra line adds 54px (18px in
  // emails), so the text is the same size whatever the number of lines or the
  // symbol.
  const exportFontSize = 18;
  const exportPixelRatio = 3;
  const lineHeight = exportFontSize * exportPixelRatio;
  // <fip-signature> leaves a 4px margin under the signature so descenders
  // aren't clipped. It's kept in the logo, on top of the lines.
  const trailingMargin = 4 * exportPixelRatio;
  // Rounding in the export can make the artwork a few pixels taller.
  const lineTolerance = 0.05;

  // Height, in lines, the symbol always takes: the flag spans two lines of
  // text, the coat of arms (4.5em) is taller than the text beside it.
  const symbolLines = { flag: 2, arms: 4.5, "arms-center": 4.5 };

  function logoLines(artworkHeight, symbol) {
    const minimum = symbolLines[symbol] ?? symbolLines.flag;
    const contentLines = (artworkHeight - trailingMargin) / lineHeight;
    if (contentLines <= minimum + lineTolerance) {
      return minimum;
    }
    return Math.ceil(contentLines - lineTolerance);
  }

  async function createLogoPng(pngDataUrl, symbol) {
    const prefix = "data:image/png;base64,";
    if (!pngDataUrl.startsWith(prefix)) {
      throw new Error("PNG export did not return a base64 PNG data URL");
    }

    const encodedPng = pngDataUrl.slice(prefix.length);
    if (!encodedPng) {
      throw new Error("PNG export returned an empty image");
    }

    const image = new Image();
    image.src = pngDataUrl;
    await image.decode();

    if (!image.naturalWidth || !image.naturalHeight) {
      throw new Error("PNG export has invalid dimensions");
    }

    // Only shrink signatures that wouldn't fit the email width.
    const scale = Math.min(1, artboardWidth / image.naturalWidth);
    const artworkWidth = Math.max(1, Math.round(image.naturalWidth * scale));
    const artworkHeight = Math.max(1, Math.round(image.naturalHeight * scale));
    const logoHeight = Math.max(
      1,
      Math.round(
        (logoLines(image.naturalHeight, symbol) * lineHeight + trailingMargin) *
          scale,
      ),
    );
    // A centred coat of arms gets equal space on either side of the signature.
    // This assumes <fip-signature> centres the arms within its own artwork.
    const x =
      symbol === "arms-center"
        ? Math.floor((artboardWidth - artworkWidth) / 2)
        : 0;

    const canvas = document.createElement("canvas");
    canvas.width = artboardWidth;
    canvas.height = logoHeight;
    const context = canvas.getContext("2d");
    if (!context) {
      throw new Error("Could not resize the generated PNG");
    }
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, x, 0, artworkWidth, artworkHeight);

    return new Promise((resolve, reject) => {
      canvas.toBlob((blob) => {
        if (blob) {
          resolve(blob);
        } else {
          reject(new Error("Could not create the resized PNG"));
        }
      }, "image/png");
    });
  }

  const signature = document.querySelector("#fip-signature");
  const fileInput = document.querySelector(
    '[data-module="file-upload"] .file-upload-field',
  );
  const generateButton = document.querySelector("#fip-generate-logo");
  const errorMessage = document.querySelector("#fip-generator-error");

  if (!signature || !fileInput || !generateButton || !errorMessage) {
    throw new Error("FIP branding generator markup is incomplete");
  }

  function requireControl(selector) {
    const control = document.querySelector(selector);
    if (!control) {
      throw new Error(`FIP branding generator is missing ${selector}`);
    }
    return control;
  }

  // Plain text of a signature, matching how <fip-signature> reads its text:
  // line prefixes (##, #, *, +) only set the style, and blank lines are spacers.
  function signaturePlainText(text) {
    return text
      .split(/\r?\n/)
      .map((line) => line.replace(/^(##|#|\*|\+)/, "").trim())
      .filter((line) => line !== "")
      .join(" ");
  }

  // The language order is a radio group, so read values from the event target
  // rather than the container.
  [
    ["#text", "text-en"],
    ["#text_fr", "text-fr"],
    ["#fip_symbol", "symbol"],
    ["#fip_lang_order", "lang-order"],
  ].forEach(([selector, attribute]) => {
    const control = requireControl(selector);
    const syncPreview = (event) =>
      signature.setAttribute(attribute, event.target.value);
    control.addEventListener("input", syncPreview);
    control.addEventListener("change", syncPreview);
  });

  // The generated logo shows the brand text, so it also serves as the logo's
  // alternative text. Remember what the alternative text would have been for the
  // brand text as loaded, so text someone wrote themselves isn't overwritten.
  const altTextFields = [
    ["#text", "#alt_text_en"],
    ["#text_fr", "#alt_text_fr"],
  ].map(([textSelector, altTextSelector]) => {
    const brandText = requireControl(textSelector);
    return {
      brandText,
      altText: requireControl(altTextSelector),
      altTextOnLoad: signaturePlainText(brandText.defaultValue),
    };
  });

  function fillAltTextFromBrandText() {
    altTextFields.forEach(({ brandText, altText, altTextOnLoad }) => {
      const generated = signaturePlainText(brandText.value);
      const current = altText.value.trim();
      // An empty brand text renders the default signature, so leave the alt text be.
      if (generated && (current === "" || current === altTextOnLoad)) {
        altText.value = generated;
      }
    });
  }

  generateButton.addEventListener("click", async () => {
    generateButton.disabled = true;
    errorMessage.hidden = true;
    errorMessage.classList.remove("error-message");
    errorMessage.textContent = "";

    try {
      const signatureContainer =
        signature.shadowRoot?.querySelector(".fip-container");
      if (!signatureContainer) {
        throw new Error("FIP signature preview is not ready");
      }

      // Export the signature at its natural width and a fixed text size,
      // whatever the size of the preview.
      const originalWidth = signatureContainer.style.width;
      const originalFontSize = signatureContainer.style.fontSize;
      signatureContainer.style.width = "max-content";
      signatureContainer.style.fontSize = `${exportFontSize}px`;
      let pngDataUrl;
      try {
        pngDataUrl = await signature.exportPng();
      } finally {
        signatureContainer.style.width = originalWidth;
        signatureContainer.style.fontSize = originalFontSize;
      }

      const png = await createLogoPng(
        pngDataUrl,
        signature.getAttribute("symbol") || "flag",
      );
      const generatedFile = new File([png], "fip-logo.png", {
        type: "image/png",
      });
      const transfer = new DataTransfer();
      transfer.items.add(generatedFile);
      fileInput.files = transfer.files;
      fillAltTextFromBrandText();
      fileInput.dispatchEvent(new Event("change", { bubbles: true }));
    } catch (error) {
      console.error("Failed to generate FIP logo", error);
      errorMessage.classList.add("error-message");
      const detail = error instanceof Error ? error.message : String(error);
      errorMessage.textContent = `${errorMessage.dataset.errorMessage} ${detail}`;
      errorMessage.hidden = false;
    } finally {
      generateButton.disabled = false;
    }
  });
})();
