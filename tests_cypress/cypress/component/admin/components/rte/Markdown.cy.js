import React from "react";
import RichTextEditor from "../../../../Notify/Admin/Components/RichTextEditor";
import { humanize } from "../../../../support/utils";
import MARKDOWN from "../../../../fixtures/markdownSamples.js";
import SimpleEditor from "../../../../../../app/assets/javascripts/tiptap/SimpleEditor";

const mountEditor = (
  initialContent = "Welcome to the Editor",
  initialMode = "rte",
) => {
  cy.mount(
    <div>
      <label id="rte-label">Template content</label>
      <input type="hidden" id="template-content" value={initialContent} />
      <input type="hidden" id="template-content_mode" value={initialMode} />
      <SimpleEditor
        inputId="template-content"
        labelId="rte-label"
        initialContent={initialContent}
        lang="en"
        modeInputId="template-content_mode"
        initialMode={initialMode}
      />
    </div>,
  );
};

describe("Markdown entering and pasting tests", () => {
  beforeEach(() => {
    mountEditor();

    RichTextEditor.Components.Toolbar().should("exist").and("be.visible");

    RichTextEditor.Components.Editor()
      .should("be.visible")
      .and("contain.text", "Welcome to the Editor")
      .click("topLeft")
      .type("{selectall}{del}{del}")
      .should("have.text", "")
      .and("have.attr", "contenteditable", "true");
  });

  it("Loads in markdown mode on initial render", () => {
    mountEditor("Welcome to the Editor", "markdown");

    RichTextEditor.Components.MarkdownEditor()
      .should("be.visible")
      .and("be.enabled")
      .and("have.value", "Welcome to the Editor");
    RichTextEditor.Components.Toolbar().should("be.visible");

    RichTextEditor.Components.ViewMarkdownButton().click();

    RichTextEditor.Components.Editor()
      .should("be.visible")
      .and("contain.text", "Welcome to the Editor");
  });

  ["markdown", "rte"].forEach((mode) => {
    it(`Preserves literal backticks on load and mode switches from ${mode}`, () => {
      const content = "`backticks` and ``double backticks`` and unmatched `";
      mountEditor(content, mode);

      RichTextEditor.Components.Toolbar().should("be.visible");
      cy.get("#template-content").should("have.value", content);

      RichTextEditor.Components.ViewMarkdownButton().click();
      cy.get("#template-content").should("have.value", content);
      RichTextEditor.Components.ViewMarkdownButton().click();
      cy.get("#template-content").should("have.value", content);

      if (mode === "markdown") {
        RichTextEditor.Components.MarkdownEditor().should("have.value", content);
      } else {
        RichTextEditor.Components.Editor().should("have.text", content);
      }
    });
  });

  it("Preserves submitted backticks when reopening without editing", () => {
    mountEditor("", "markdown");
    RichTextEditor.Components.MarkdownEditor().type("`backticks`");
    cy.get("#template-content")
      .should("have.value", "`backticks`")
      .invoke("val")
      .then((savedContent) => {
        mountEditor(savedContent, "markdown");
      });

    RichTextEditor.Components.MarkdownEditor()
      .should("be.enabled")
      .and("have.value", "`backticks`");
    cy.get("#template-content").should("have.value", "`backticks`");
  });

  [1, 2, 3].forEach((count) => {
    it(`Preserves ${count} literal backslashes before backticks in email round trips`, () => {
      const literal = "\\".repeat(count) + "`escaped" + "\\".repeat(count) + "`";
      const markdown =
        "\\".repeat(count * 2) + "`escaped" + "\\".repeat(count * 2) + "`";
      mountEditor(markdown);

      RichTextEditor.Components.Editor().should("have.text", literal);
      cy.get("#template-content").should("have.value", markdown);
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().should("have.value", markdown);
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.Editor().should("have.text", literal);
      cy.get("#template-content")
        .should("have.value", markdown)
        .invoke("val")
        .then((savedContent) => {
          mountEditor(savedContent);
        });
      RichTextEditor.Components.Editor().should("have.text", literal);
      cy.get("#template-content").should("have.value", markdown);
    });
  });

  it("Treats single backslashes before email backticks as Markdown escapes", () => {
    mountEditor("\\`escaped\\`");

    RichTextEditor.Components.Editor().should("have.text", "`escaped`");
    cy.get("#template-content").should("have.value", "`escaped`");
    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should("have.value", "`escaped`");
    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.Editor().should("have.text", "`escaped`");
    cy.get("#template-content").should("have.value", "`escaped`");
  });

  it("Preserves HTML escaping and other markdown syntax alongside backticks", () => {
    const content =
      "`backticks` &lt;literal&gt; **bold** *italic* \\*literal stars\\*";
    mountEditor(content);

    RichTextEditor.Components.Editor().should(
      "have.text",
      "`backticks` <literal> bold italic *literal stars*",
    );
    RichTextEditor.Components.Editor().find("literal").should("not.exist");
    RichTextEditor.Components.Editor().find("strong").should("have.text", "bold");
    RichTextEditor.Components.Editor().find("em").should("have.text", "italic");
    cy.get("#template-content").should("have.value", content);

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should("have.value", content);
    RichTextEditor.Components.ViewMarkdownButton().click();
    cy.get("#template-content").should("have.value", content);
  });

  it("Does not remove backslashes before backticks in link targets", () => {
    const href = "https://example.com/path\\`part";
    mountEditor(`<a href="${href}">\`label\`</a>`);

    RichTextEditor.Components.Editor()
      .find("a")
      .should("have.attr", "href", href)
      .and("have.text", "`label`");
    cy.get("#template-content").should("have.value", `[\`label\`](${href})`);
  });

  Object.entries(MARKDOWN).forEach(([key, { before, expected }]) => {
    it(`Correctly renders markdown for ${humanize(key)}`, () => {
      RichTextEditor.Components.Editor().type(before, {
        delay: 10,
        timeout: Math.max(before.length * 25, 15000),
      });

      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().should("have.text", expected);

      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().should("not.exist");

      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().should("have.text", expected);
    });
  });

  it("Variables are correctly rendered coming back from markdown view", () => {
    RichTextEditor.Components.Editor().type(MARKDOWN.VARIABLES.before);

    RichTextEditor.Components.Editor()
      .find('span[data-type="variable"]')
      .should("have.length", 9);

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should(
      "have.text",
      MARKDOWN.VARIABLES.expected,
    );
    RichTextEditor.Components.ViewMarkdownButton().click();

    RichTextEditor.Components.Editor()
      .find('span[data-type="variable"]')
      .should("have.length", 9);
  });

  it("Links are correctly rendered coming back from markdown view", () => {
    RichTextEditor.Components.Editor().type(MARKDOWN.LINKS.before, {
      timeout: 15000,
    });

    RichTextEditor.Components.Editor().find("a").should("have.length", 10);

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should(
      "have.text",
      MARKDOWN.LINKS.expected,
    );
    RichTextEditor.Components.ViewMarkdownButton().click();

    RichTextEditor.Components.Editor().find("a").should("have.length", 10);
  });

  it("Renders initial markdown samples correctly after converting to markdown", () => {
    const concatenatedExpected = Object.values(MARKDOWN)
      .map(({ expected }) => expected)
      .join("\n\n");

    mountEditor(concatenatedExpected);

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should(
      "have.text",
      concatenatedExpected,
    );
  });

  it("Nested parentheses around variable round-trip: (((var)))", () => {
    RichTextEditor.Components.Editor().type("(((var)))");

    RichTextEditor.Components.Editor()
      .find('span[data-type="variable"]')
      .should("have.length", 1)
      .and(($el) => {
        expect($el.text()).to.equal("var");
      });

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should("have.text", "(((var)))");

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.Editor()
      .find('span[data-type="variable"]')
      .should("have.length", 1)
      .and(($el) => {
        expect($el.text()).to.equal("var");
      });
  });

  it("RTL blocks are correctly rendered coming back from markdown view", () => {
    RichTextEditor.Components.Editor().type(MARKDOWN.RTL_BLOCKS.before, {
      timeout: 15000,
    });

    RichTextEditor.Components.Editor()
      .find('div[data-type="rtl-block"]')
      .should("have.length", 6);

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should(
      "have.text",
      MARKDOWN.RTL_BLOCKS.expected,
    );
    RichTextEditor.Components.ViewMarkdownButton().click();

    RichTextEditor.Components.Editor()
      .find('div[data-type="rtl-block"]')
      .should("have.length", 6);
  });

  it("Inline conditionals are correctly rendered coming back from markdown view", () => {
    RichTextEditor.Components.Editor().type(MARKDOWN.INLINE_CONDITIONALS.before);

    RichTextEditor.Components.Editor()
      .find('span[data-type="conditional-inline"]')
      .should("have.length", 1);

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should(
      "have.text",
      MARKDOWN.INLINE_CONDITIONALS.expected,
    );
    RichTextEditor.Components.ViewMarkdownButton().click();

    RichTextEditor.Components.Editor()
      .find('span[data-type="conditional-inline"]')
      .should("have.length", 1);
  });

  it("Block conditionals are correctly rendered coming back from markdown view", () => {
    RichTextEditor.Components.Editor().type(MARKDOWN.BLOCK_CONDITIONALS.before);

    RichTextEditor.Components.Editor()
      .find('div[data-type="conditional"]')
      .should("have.length", 1);

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should(
      "have.text",
      MARKDOWN.BLOCK_CONDITIONALS.expected,
    );
    RichTextEditor.Components.ViewMarkdownButton().click();

    RichTextEditor.Components.Editor()
      .find('div[data-type="conditional"]')
      .should("have.length", 1);
  });

  it("Language blocks (EN and FR) are correctly rendered coming back from markdown view", () => {
    RichTextEditor.Components.Editor().type(MARKDOWN.LANG_BLOCKS.before, {
      timeout: 30000,
    });

    RichTextEditor.Components.Editor().find('div[lang="en-CA"]').should("have.length", 9);
    RichTextEditor.Components.Editor().find('div[lang="fr-CA"]').should("have.length", 9);

    RichTextEditor.Components.ViewMarkdownButton().click();
    RichTextEditor.Components.MarkdownEditor().should(
      "have.text",
      MARKDOWN.LANG_BLOCKS.expected,
    );
    RichTextEditor.Components.ViewMarkdownButton().click();

    RichTextEditor.Components.Editor().find('div[lang="en-CA"]').should("have.length", 9);
    RichTextEditor.Components.Editor().find('div[lang="fr-CA"]').should("have.length", 9);
  });

  context("Pasting nested lists into rich text", () => {
    ["rte", "markdown"].forEach((mode) => {
      it(`keeps source-wrapped Word text on one line when pasted into ${mode}`, () => {
        mountEditor("", mode);
        cy.readFile("../tests/javascripts/fixtures/word-mac-nested-list-clipboard.html").then((html) => {
          const editor = mode === "rte"
            ? RichTextEditor.Components.Editor()
            : RichTextEditor.Components.MarkdownEditor().should("be.enabled");
          editor.trigger("paste", {
            clipboardData: {
              getData: (type) => type === "text/html" ? html : "Grand child of 3",
            },
          });
        });

        cy.get("#template-content").invoke("val").should((markdown) => {
          expect(markdown).to.contain("- Grand child of 3");
          expect(markdown.split("\n")).to.have.length(7);
        });
        if (mode === "rte") {
          RichTextEditor.Components.Editor().find("li > p").last()
            .should("have.html", "Grand child of 3");
          RichTextEditor.Components.Editor().find("br").should("not.exist");
        }
      });
    });

    const rows = [
      [1, "1.", "Item 1"],
      [1, "2.", "Item 2"],
      [2, "a.", "Child of 2"],
      [2, "b.", "Child of 2"],
      [1, "3.", "Item 3"],
      [2, "a.", "Child of 3"],
      [3, "i.", "Grand<br>child of 3"],
    ];
    const html = rows.map(([level, marker, text]) =>
      `<p style="mso-list:l0 level${level} lfo1"><span style="mso-list: Ignore">${marker}\t</span>${text}</p>`
    ).join("\n");
    const markdown = [
      "1. Item 1",
      "1. Item 2",
      "   - Child of 2",
      "   - Child of 2",
      "1. Item 3",
      "   - Child of 3",
      "      - Grand",
      "        child of 3",
    ].join("\n");

    ["Word HTML", "plain Markdown"].forEach((source) => {
      it(`does not insert structural newlines on first paste from ${source}`, () => {
        RichTextEditor.Components.Editor().trigger("paste", {
          clipboardData: {
            getData: (type) => type === "text/html"
              ? (source === "Word HTML" ? html : "")
              : markdown,
          },
        });

        RichTextEditor.Components.Editor().find("li > p").should(($paragraphs) => {
          expect([...$paragraphs].map((p) => p.textContent)).to.deep.equal([
            "Item 1", "Item 2", "Child of 2", "Child of 2",
            "Item 3", "Child of 3", "Grandchild of 3",
          ]);
        });
        RichTextEditor.Components.Editor().find("ol > li > ul > li > ul > li > p")
          .should("have.html", "Grand<br>child of 3");
        RichTextEditor.Components.Editor().find("br").should("have.length", 1);
        cy.get("#template-content").invoke("val").should("not.match", /\n[ \t]*\n/);
      });
    });

    it("preserves intentional spaces and line breaks during paste", () => {
      const content = "- Parent  with  spaces\n   - First line\n     Second line";
      RichTextEditor.Components.Editor().trigger("paste", {
        clipboardData: {
          getData: (type) => type === "text/plain" ? content : "",
        },
      });
      RichTextEditor.Components.Editor().find("li > p").first()
        .should("have.text", "Parent  with  spaces");
      RichTextEditor.Components.Editor().find("li > ul > li > p")
        .should("have.html", "First line<br>Second line");
    });

    it("preserves surrounding text and boundary spaces for inline paste", () => {
      RichTextEditor.Components.Editor().type("Beforeafter").then(($editor) => {
        $editor[0].editor.commands.setTextSelection(7);
        cy.wrap($editor).trigger("paste", {
          clipboardData: {
            getData: (type) => type === "text/plain" ? " **bold** " : "",
          },
        });
      });
      cy.get("#template-content").should("have.value", "Before **bold** after");
      RichTextEditor.Components.Editor().find("strong").should("have.text", "bold");
    });
  });

  context("Pasting Word content in Markdown mode", () => {
    it("keeps cleared content empty after a converted paste", () => {
      mountEditor("", "markdown");
      RichTextEditor.Components.MarkdownEditor().should("be.enabled").trigger("paste", {
        clipboardData: {
          getData: (type) => type === "text/html" ? "<p><b>bold</b></p>" : "bold",
        },
      });
      RichTextEditor.Components.MarkdownEditor().should("have.value", "**bold**").clear();
      cy.get("#template-content").should("have.value", "");
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.Editor().should("have.text", "");
    });

    it("converts mixed nested lists without source markers, tabs or blank lines", () => {
      mountEditor("", "markdown");
      const rows = [
        [1, "1.", "Item 1"],
        [1, "2.", "Item 2"],
        [2, "a.", "Child of 2"],
        [2, "b.", "Child of 2"],
        [1, "3.", "Item 3"],
        [2, "a.", "Child of 3"],
        [3, "i.", "Grand child of 3"],
      ];
      const html = rows.map(([level, marker, text]) =>
        `<p style="mso-list:l0 level${level} lfo1"><span style="mso-list: Ignore">${marker}\t</span>${text}</p>`
      ).join("\n");
      const expected = [
        "1. Item 1",
        "1. Item 2",
        "   - Child of 2",
        "   - Child of 2",
        "1. Item 3",
        "   - Child of 3",
        "      - Grand child of 3",
      ].join("\n");

      RichTextEditor.Components.MarkdownEditor().should("be.enabled").trigger("paste", {
        clipboardData: {
          getData: (type) => type === "text/html" ? html : rows.map((row) => `${row[1]}\t${row[2]}`).join("\n"),
        },
      });

      RichTextEditor.Components.MarkdownEditor().should("have.value", expected);
      cy.get("#template-content").should("have.value", expected);
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.Editor().find("ol > li").should("have.length", 3);
      RichTextEditor.Components.Editor().find("ol > li > ul > li > ul > li")
        .should("have.length", 1).and("have.text", "Grand child of 3");
    });

    [7, 14].forEach((selectionEnd) => {
      it(`inserts converted text at selection 7-${selectionEnd} and retains the caret`, () => {
        mountEditor("Before replace after", "markdown");
        const expected = selectionEnd === 7
          ? "Before **bold**replace after"
          : "Before **bold** after";

        RichTextEditor.Components.MarkdownEditor().should("be.enabled").focus().then(($textarea) => {
          $textarea[0].setSelectionRange(7, selectionEnd);
          cy.wrap($textarea).trigger("paste", {
            clipboardData: {
              getData: (type) => type === "text/html" ? "<p><b>bold</b></p>" : "bold",
            },
          });
        });

        RichTextEditor.Components.MarkdownEditor().should("have.value", expected)
          .and(($textarea) => {
            expect($textarea[0].selectionStart).to.equal(15);
            expect($textarea[0].selectionEnd).to.equal(15);
          }).type("!");
        cy.get("#template-content").should(
          "have.value",
          expected.slice(0, 15) + "!" + expected.slice(15),
        );
      });
    });

    it("normalizes blockquotes to the stored caret marker", () => {
      mountEditor("", "markdown");
      RichTextEditor.Components.MarkdownEditor().should("be.enabled").trigger("paste", {
        clipboardData: {
          getData: (type) => type === "text/html" ? "<blockquote><p>Quote</p></blockquote>" : "Quote",
        },
      });
      cy.get("#template-content").should("have.value", "^ Quote");
    });

    ["", "<p></p>"].forEach((html) => {
      it(`leaves native plain-text paste unchanged with HTML ${JSON.stringify(html)}`, () => {
        mountEditor("", "markdown");
        RichTextEditor.Components.MarkdownEditor().should("be.enabled").then(($textarea) => {
          const event = new $textarea[0].ownerDocument.defaultView.Event("paste", {
            bubbles: true,
            cancelable: true,
          });
          event.clipboardData = {
            getData: (type) => type === "text/html" ? html : "**literal Markdown**",
          };
          $textarea[0].dispatchEvent(event);
          expect(event.defaultPrevented).to.equal(false);
        });
      });
    });
  });

  context("Pasting markdown content", () => {
    it("RTL blocks are correctly rendered when pasted", () => {
      RichTextEditor.Components.Editor().click("topLeft").type("{selectall}{del}{del}");

      RichTextEditor.Components.Editor().then(($editor) => {
        cy.wrap($editor).trigger("paste", {
          force: true,
          clipboardData: {
            getData: (type) => type === "text/plain" ? MARKDOWN.RTL_BLOCKS.expected : "",
            types: ["text/plain"],
          },
        });
      });

      RichTextEditor.Components.Editor().find('div[data-type="rtl-block"]').should("have.length", 6);
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().should(
        "have.text",
        MARKDOWN.RTL_BLOCKS.expected,
      );
    });

    it("Inline conditionals are correctly rendered when pasted", () => {
      RichTextEditor.Components.Editor().click("topLeft").type("{selectall}{del}{del}");

      RichTextEditor.Components.Editor().then(($editor) => {
        cy.wrap($editor).trigger("paste", {
          force: true,
          clipboardData: {
            getData: (type) => type === "text/plain" ? MARKDOWN.INLINE_CONDITIONALS.expected : "",
            types: ["text/plain"],
          },
        });
      });

      RichTextEditor.Components.Editor()
        .find('span[data-type="conditional-inline"]')
        .should("have.length", 1);
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().should(
        "have.text",
        MARKDOWN.INLINE_CONDITIONALS.expected,
      );
    });

    it("Block conditionals are correctly rendered when pasted", () => {
      RichTextEditor.Components.Editor().click("topLeft").type("{selectall}{del}{del}");

      RichTextEditor.Components.Editor().then(($editor) => {
        cy.wrap($editor).trigger("paste", {
          force: true,
          clipboardData: {
            getData: (type) => type === "text/plain" ? MARKDOWN.BLOCK_CONDITIONALS.expected : "",
            types: ["text/plain"],
          },
        });
      });

      RichTextEditor.Components.Editor().find('div[data-type="conditional"]').should("have.length", 1);
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().should(
        "have.text",
        MARKDOWN.BLOCK_CONDITIONALS.expected,
      );
    });

    it("Language blocks (EN and FR) are correctly rendered when pasted", () => {
      RichTextEditor.Components.Editor().click("topLeft").type("{selectall}{del}{del}");

      RichTextEditor.Components.Editor().then(($editor) => {
        cy.wrap($editor).trigger("paste", {
          force: true,
          clipboardData: {
            getData: (type) => type === "text/plain" ? MARKDOWN.LANG_BLOCKS.expected : "",
            types: ["text/plain"],
          },
        });
      });

      RichTextEditor.Components.Editor().find('div[lang="en-CA"]').should("have.length", 9);
      RichTextEditor.Components.Editor().find('div[lang="fr-CA"]').should("have.length", 9);
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().should(
        "have.text",
        MARKDOWN.LANG_BLOCKS.expected,
      );
    });

    Object.entries(MARKDOWN).forEach(([key, { expected }]) => {
      it(`Correctly preserves markdown when pasted for ${humanize(key)}`, () => {
        RichTextEditor.Components.Editor().click("topLeft").type("{selectall}{del}{del}");

        RichTextEditor.Components.Editor().then(($editor) => {
          cy.wrap($editor).trigger("paste", {
            force: true,
            clipboardData: {
              getData: (type) => type === "text/plain" ? expected : "",
              types: ["text/plain"],
            },
          });
        });

        RichTextEditor.Components.ViewMarkdownButton().click();
        RichTextEditor.Components.MarkdownEditor().should("have.text", expected);

        RichTextEditor.Components.ViewMarkdownButton().click();
        RichTextEditor.Components.MarkdownEditor().should("not.exist");

        RichTextEditor.Components.ViewMarkdownButton().click();
        RichTextEditor.Components.MarkdownEditor().should("have.text", expected);
      });
    });
  });

  describe("Heading space auto-fix (markdown conversion)", () => {
    it("Converts `#heading` to `# heading` when switching from markdown view", () => {
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().clear().type("#heading");
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.Editor().find("h1").should("contain.text", "heading");
    });

    it("Converts `##heading` to `## heading` when switching from markdown view", () => {
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().clear().type("##heading");
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.Editor().find("h2").should("contain.text", "heading");
    });

    it("Leaves `# heading` unchanged when switching from markdown view", () => {
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().clear().type("# heading");
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.Editor().find("h1").should("contain.text", "heading");
    });

    it("Leaves `## heading` unchanged when switching from markdown view", () => {
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor().clear().type("## heading");
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.Editor().find("h2").should("contain.text", "heading");
    });

    it("Preserves other markdown content when fixing heading spacing", () => {
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.MarkdownEditor()
        .clear()
        .type("#heading\n\nSome **bold** text");
      RichTextEditor.Components.ViewMarkdownButton().click();
      RichTextEditor.Components.Editor().find("h1").should("contain.text", "heading");
      RichTextEditor.Components.Editor().find("strong").should("contain.text", "bold");
    });
  });
});
