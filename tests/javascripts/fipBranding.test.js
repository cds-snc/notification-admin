describe("FIP branding generator", () => {
  let fileInput;
  let selectedFiles;
  let previousDataTransfer;
  let previousImage;
  let previousCanvasGetContext;
  let previousCanvasToBlob;
  let canvasDimensions;
  let artworkDimensions;
  let imageDimensions;

  beforeEach(() => {
    document.body.innerHTML = `
      <form data-module="file-upload">
        <textarea id="text" name="text"></textarea>
        <textarea id="text_fr" name="text_fr"></textarea>
        <select id="fip_symbol" name="fip_symbol"><option value="flag">Flag</option><option value="arms">Arms</option><option value="arms-center">Centred arms</option></select>
        <fieldset id="fip_lang_order">
          <input type="radio" id="fip_lang_order-0" name="fip_lang_order" value="en" checked>
          <input type="radio" id="fip_lang_order-1" name="fip_lang_order" value="fr">
        </fieldset>
        <input class="file-upload-field" type="file">
        <input id="alt_text_en" name="alt_text_en">
        <input id="alt_text_fr" name="alt_text_fr">
      </form>
      <div id="fip-signature"></div>
      <p id="fip-generator-error" data-error-message="The logo could not be generated." hidden></p>
      <button id="fip-generate-logo" type="button"></button>
    `;

    fileInput = document.querySelector(".file-upload-field");
    selectedFiles = [];
    canvasDimensions = null;
    artworkDimensions = null;
    imageDimensions = { width: 940, height: 120 };
    Object.defineProperty(fileInput, "files", {
      configurable: true,
      get: () => selectedFiles,
      set: (files) => {
        selectedFiles = files;
      },
    });

    previousDataTransfer = global.DataTransfer;
    global.DataTransfer = class {
      constructor() {
        this._files = [];
        this.items = { add: (file) => this._files.push(file) };
      }

      get files() {
        return this._files;
      }
    };

    const signature = document.querySelector("#fip-signature");
    signature.attachShadow({ mode: "open" });
    const signatureContainer = document.createElement("div");
    signatureContainer.className = "fip-container";
    Object.defineProperty(signatureContainer, "style", {
      configurable: true,
      value: { width: "100%", fontSize: "" },
    });
    signature.shadowRoot.appendChild(signatureContainer);

    previousImage = global.Image;
    global.Image = class {
      get naturalWidth() {
        return imageDimensions.width;
      }

      get naturalHeight() {
        return imageDimensions.height;
      }

      decode() {
        return Promise.resolve();
      }

      set src(value) {
        this.dataUrl = value;
      }
    };

    previousCanvasGetContext = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, "getContext");
    previousCanvasToBlob = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, "toBlob");
    Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
      configurable: true,
      value: () => ({
        fillRect: jest.fn(),
        drawImage: (image, x, y, width, height) => {
          artworkDimensions = { x, y, width, height };
        },
      }),
    });
    Object.defineProperty(HTMLCanvasElement.prototype, "toBlob", {
      configurable: true,
      value: function (callback, type) {
        canvasDimensions = { width: this.width, height: this.height };
        callback(new Blob(["resized"], { type }));
      },
    });

  });

  afterEach(() => {
    document.body.innerHTML = "";
    global.DataTransfer = previousDataTransfer;
    global.Image = previousImage;
    if (previousCanvasGetContext) {
      Object.defineProperty(HTMLCanvasElement.prototype, "getContext", previousCanvasGetContext);
    } else {
      delete HTMLCanvasElement.prototype.getContext;
    }
    if (previousCanvasToBlob) {
      Object.defineProperty(HTMLCanvasElement.prototype, "toBlob", previousCanvasToBlob);
    } else {
      delete HTMLCanvasElement.prototype.toBlob;
    }
    jest.resetModules();
  });

  test("updates the preview attributes from the generator controls", () => {
    require("../../app/assets/javascripts/fipBranding.js");

    const text = document.querySelector("#text");
    text.value = "Department";
    text.dispatchEvent(new Event("input"));

    expect(document.querySelector("#fip-signature").getAttribute("text-en")).toBe("Department");
  });

  test("updates the preview language order from the radio group", () => {
    require("../../app/assets/javascripts/fipBranding.js");

    const french = document.querySelector("#fip_lang_order-1");
    french.checked = true;
    french.dispatchEvent(new Event("change", { bubbles: true }));

    expect(document.querySelector("#fip-signature").getAttribute("lang-order")).toBe("fr");
  });

  test("sends the generator settings with the generated logo", async () => {
    const signature = document.querySelector("#fip-signature");
    signature.exportPng = jest.fn().mockResolvedValue("data:image/png;base64,AAAA");
    let submitted;
    fileInput.addEventListener("change", () => {
      submitted = Object.fromEntries(new FormData(fileInput.form));
    });

    require("../../app/assets/javascripts/fipBranding.js");
    document.querySelector("#text").value = "Department\nof Things";
    document.querySelector("#text_fr").value = "Ministère\ndes Choses";
    document.querySelector("#fip_symbol").value = "arms";
    document.querySelector("#fip_lang_order-1").checked = true;
    document.querySelector("#fip-generate-logo").click();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(submitted).toMatchObject({
      text: "Department\nof Things",
      text_fr: "Ministère\ndes Choses",
      fip_symbol: "arms",
      fip_lang_order: "fr",
      alt_text_en: "Department of Things",
      alt_text_fr: "Ministère des Choses",
    });
  });

  describe("alternative text", () => {
    async function generate() {
      document.querySelector("#fip-signature").exportPng = jest
        .fn()
        .mockResolvedValue("data:image/png;base64,AAAA");
      document.querySelector("#fip-generate-logo").click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    }

    test("uses the brand text without style markers or blank lines", async () => {
      require("../../app/assets/javascripts/fipBranding.js");
      document.querySelector("#text").value = "## Department\n\n*of Things\n+ and Stuff";

      await generate();

      expect(document.querySelector("#alt_text_en").value).toBe("Department of Things and Stuff");
    });

    test("updates alternative text that still matches the brand text as loaded", async () => {
      document.querySelector("#text").textContent = "Old\nDepartment";
      document.querySelector("#alt_text_en").value = "Old Department";
      require("../../app/assets/javascripts/fipBranding.js");
      document.querySelector("#text").value = "New\nDepartment";

      await generate();

      expect(document.querySelector("#alt_text_en").value).toBe("New Department");
    });

    test("keeps alternative text someone wrote themselves", async () => {
      document.querySelector("#text").textContent = "Old\nDepartment";
      document.querySelector("#alt_text_en").value = "Department of Old Things, Canada";
      require("../../app/assets/javascripts/fipBranding.js");
      document.querySelector("#text").value = "New\nDepartment";

      await generate();

      expect(document.querySelector("#alt_text_en").value).toBe("Department of Old Things, Canada");
    });

    test("leaves alternative text alone when there is no brand text", async () => {
      document.querySelector("#alt_text_fr").value = "Gouvernement du Canada";
      require("../../app/assets/javascripts/fipBranding.js");

      await generate();

      expect(document.querySelector("#alt_text_en").value).toBe("");
      expect(document.querySelector("#alt_text_fr").value).toBe("Gouvernement du Canada");
    });

    test("is not changed when the logo can't be generated", async () => {
      require("../../app/assets/javascripts/fipBranding.js");
      document.querySelector("#text").value = "Department";
      document.querySelector("#fip-signature").exportPng = jest
        .fn()
        .mockRejectedValue(new Error("Export failed"));
      const consoleError = jest.spyOn(console, "error").mockImplementation(() => {});

      document.querySelector("#fip-generate-logo").click();
      await new Promise((resolve) => setTimeout(resolve, 0));

      expect(document.querySelector("#alt_text_en").value).toBe("");
      consoleError.mockRestore();
    });
  });

  async function generateLogo({ symbol = "flag" } = {}) {
    const signature = document.querySelector("#fip-signature");
    signature.setAttribute("symbol", symbol);
    signature.exportPng = jest.fn().mockResolvedValue("data:image/png;base64,AAAA");

    require("../../app/assets/javascripts/fipBranding.js");
    document.querySelector("#fip-generate-logo").click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  }

  test("exports a PNG through the existing file uploader", async () => {
    const signature = document.querySelector("#fip-signature");
    const signatureContainer = signature.shadowRoot.querySelector(".fip-container");
    signature.exportPng = jest.fn().mockImplementation(() => {
      expect(signatureContainer.style.width).toBe("max-content");
      expect(signatureContainer.style.fontSize).toBe("18px");
      return Promise.resolve("data:image/png;base64,AAAA");
    });
    const changeHandler = jest.fn();
    fileInput.addEventListener("change", changeHandler);

    require("../../app/assets/javascripts/fipBranding.js");
    document.querySelector("#fip-generate-logo").click();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(signature.exportPng).toHaveBeenCalled();
    expect(selectedFiles[0]).toBeInstanceOf(File);
    expect(selectedFiles[0].name).toBe("fip-logo.png");
    expect(selectedFiles[0].type).toBe("image/png");
    expect(selectedFiles[0].size).toBe(7);
    expect(signatureContainer.style.width).toBe("100%");
    expect(signatureContainer.style.fontSize).toBe("");
    expect(changeHandler).toHaveBeenCalled();
  });

  test("draws a two-line flag signature and its 4px margin on a 1680px wide artboard", async () => {
    await generateLogo();

    expect(canvasDimensions).toEqual({ width: 1680, height: 120 });
    expect(artworkDimensions).toEqual({ x: 0, y: 0, width: 940, height: 120 });
  });

  test("tolerates rounding in the exported signature height", async () => {
    imageDimensions = { width: 940, height: 122 };

    await generateLogo();

    expect(canvasDimensions).toEqual({ width: 1680, height: 120 });
  });

  test.each([
    [3, 174, 174],
    [4, 228, 228],
  ])("adds 54px for each line of a %i-line signature", async (lines, exportedHeight, logoHeight) => {
    imageDimensions = { width: 940, height: exportedHeight };

    await generateLogo();

    expect(canvasDimensions).toEqual({ width: 1680, height: logoHeight });
    expect(artworkDimensions).toEqual({ x: 0, y: 0, width: 940, height: exportedHeight });
  });

  test("gives a line to a larger line of text that doesn't fill it", async () => {
    // "##" lines are 1.6875em high: 1.6875 + 1 lines = 2.6875 lines.
    imageDimensions = { width: 940, height: 157 };

    await generateLogo();

    expect(canvasDimensions).toEqual({ width: 1680, height: 174 });
  });

  test.each(["arms", "arms-center"])(
    "keeps %s signatures at the height of the coat of arms",
    async (symbol) => {
      imageDimensions = { width: 940, height: 255 };

      await generateLogo({ symbol });

      expect(canvasDimensions).toEqual({ width: 1680, height: 255 });
    },
  );

  test("grows arms signatures by whole lines when the text is taller than the coat of arms", async () => {
    // 5 lines of text, the arms' 0.3125em baseline offset and the 4px margin.
    imageDimensions = { width: 940, height: 299 };

    await generateLogo({ symbol: "arms" });

    expect(canvasDimensions).toEqual({ width: 1680, height: 336 });
  });

  test("draws left-aligned signatures at the left of the artboard", async () => {
    imageDimensions = { width: 1000, height: 255 };

    await generateLogo({ symbol: "arms" });

    expect(artworkDimensions).toEqual({ x: 0, y: 0, width: 1000, height: 255 });
  });

  test("centres signatures with a centred coat of arms", async () => {
    imageDimensions = { width: 1000, height: 255 };

    await generateLogo({ symbol: "arms-center" });

    expect(artworkDimensions).toEqual({ x: 340, y: 0, width: 1000, height: 255 });
  });

  test("shrinks signatures wider than the email", async () => {
    imageDimensions = { width: 3360, height: 174 };

    await generateLogo();

    expect(canvasDimensions).toEqual({ width: 1680, height: 87 });
    expect(artworkDimensions).toEqual({ x: 0, y: 0, width: 1680, height: 87 });
  });

  test("shows an error when export does not return a PNG data URL", async () => {
    const signature = document.querySelector("#fip-signature");
    signature.exportPng = jest.fn().mockResolvedValue("data:image/jpeg;base64,AAAA");
    const consoleError = jest.spyOn(console, "error").mockImplementation(() => {});

    require("../../app/assets/javascripts/fipBranding.js");
    document.querySelector("#fip-generate-logo").click();
    await new Promise((resolve) => setTimeout(resolve, 0));

    const errorMessage = document.querySelector("#fip-generator-error");
    expect(errorMessage.hidden).toBe(false);
    expect(errorMessage.textContent).toContain("base64 PNG data URL");
    expect(selectedFiles).toHaveLength(0);
    consoleError.mockRestore();
  });

  test("shows an error when PNG export fails", async () => {
    const signature = document.querySelector("#fip-signature");
    signature.exportPng = jest.fn().mockRejectedValue(new Error("Export failed"));
    const consoleError = jest.spyOn(console, "error").mockImplementation(() => {});

    require("../../app/assets/javascripts/fipBranding.js");
    document.querySelector("#fip-generate-logo").click();
    await new Promise((resolve) => setTimeout(resolve, 0));

    const errorMessage = document.querySelector("#fip-generator-error");
    expect(errorMessage.hidden).toBe(false);
    expect(errorMessage.textContent).toContain("Export failed");
    consoleError.mockRestore();
  });
});
