import fs from "fs";
import path from "path";
import { wordHtmlToMarkdown } from "../../app/assets/javascripts/tiptap/utils/wordPaste";

// Real text/html clipboard payload captured from Word for Mac
const wordMacHtml = fs.readFileSync(
  path.join(__dirname, "fixtures", "word-mac-clipboard.html"),
  "utf8",
);
const wordNestedListHtml = fs.readFileSync(
  path.join(__dirname, "fixtures", "word-mac-nested-list-clipboard.html"),
  "utf8",
);

describe("wordHtmlToMarkdown with a real Word clipboard payload", () => {
  const markdown = wordHtmlToMarkdown(wordMacHtml);
// 
  test("converts the whole document", () => {
    expect(markdown).toBe(
      [
        "# Heading 1",
        "## Heading 2",
        "Hello **((na_me))!**",
        "This is a **bold test** and an *italics test*.",
        "This [is a link](https://www.google.ca/).",
        "- Item 1\n- Item 2",
        "1. Asfsa\n1. Asdasd\n1. Asd",
      ].join("\n\n"),
    );
  });

  test.each([
    ["heading 1", "# Heading 1"],
    ["heading 2", "## Heading 2"],
    ["bold", "**bold test**"],
    ["italics", "*italics test*"],
    ["link", "[is a link](https://www.google.ca/)"],
    ["variable (underscore not escaped)", "((na_me))"],
    ["bullet list", "- Item 1\n- Item 2"],
    ["numbered list", "1. Asfsa\n1. Asdasd\n1. Asd"],
  ])("includes %s", (_name, expected) => {
    expect(markdown).toContain(expected);
  });

  test("does not leak Word-specific markup", () => {
    expect(markdown).not.toMatch(/<|mso-|supportLists|StartFragment|&nbsp;/);
  });
});

describe("wordHtmlToMarkdown with other formatting", () => {
  test.each([
    ["bold via style", '<p><span style="font-weight:bold">a</span></p>', "**a**"],
    ["italics via style", '<p><span style="font-style:italic">a</span></p>', "*a*"],
    ["bold and italics", "<p><b><i>a</i></b></p>", "***a***"],
    ["empty formatted inline space", "<p>Before<b><i> </i></b>after</p>", "Before after"],
    ["formatted line break", "<p>Before<b><i><br></i></b>after</p>", "Before\nafter"],
    [
      "mailto link",
      '<p><a href="mailto:a@b.ca">a@b.ca</a></p>',
      "[a@b.ca](mailto:a@b.ca)",
    ],
    [
      "link with bold text",
      '<p><a href="https://example.com"><b>a</b></a></p>',
      "[**a**](https://example.com)",
    ],
    ["bookmark without href", '<p><a name="_Toc1">a</a></p>', "a"],
    ["nested list", "<ul><li>a<ul><li>b</li></ul></li></ul>", "- a\n   - b"],
    ["heading 3 maps to heading 2", "<h3>a</h3>", "## a"],
    ["line break", "<p>a<br>b</p>", "a\nb"],
    ["HTML source whitespace", "<p>Grand \r\n\t child of 3</p>", "Grand child of 3"],
    ["nonbreaking space", "<p>Grand&nbsp;child<br>of 3</p>", "Grand\u00a0child\nof 3"],
    ["blockquote", "<blockquote><p>a</p></blockquote>", "> a"],
    ["underline is dropped", "<p><u>a</u></p>", "a"],
    ["markdown characters are escaped", "<p>2 * 3 [x]</p>", "2 \\* 3 \\[x\\]"],
    ["empty semantic list item is skipped", "<ol><li></li><li>a</li></ol>", "1. a"],
  ])("%s", (_name, html, expected) => {
    expect(wordHtmlToMarkdown(html)).toBe(expected);
  });

  test.each([
    "<b><i><o:p>&nbsp;</o:p></i></b>",
    '<span style="font-weight:bold;font-style:italic"> \t\n </span>',
    "<strong><em></em></strong>",
  ])("does not emit formatting markers for an empty Word paragraph: %s", (emptyLine) => {
    expect(wordHtmlToMarkdown(
      `<p>Line 1</p><p class="MsoNormal">${emptyLine}</p><p>Line 3</p>`,
    )).toBe("Line 1\n\nLine 3");
  });

  describe("wordHtmlToMarkdown list normalization", () => {
    const expected = [
      "1. Item 1",
      "1. Item 2",
      "   - Child of 2",
      "   - Child of 2",
      "1. Item 3",
      "   - Child of 3",
      "      - Grand child of 3",
    ].join("\n");

    test("collapses source line wrapping in a captured Word nested list", () => {
      expect(wordHtmlToMarkdown(wordNestedListHtml)).toBe(expected);
    });

    test.each(["mso-list:Ignore", "mso-list: Ignore"])(
      "normalizes Word list markers and indentation with %s",
      (markerStyle) => {
        const html = [
          [1, "1.", "Item 1"],
          [1, "2)", "Item 2"],
          [2, "a.", "Child of 2"],
          [2, "b.", "Child of 2"],
          [1, "3.", "Item 3"],
          [2, "a.", "Child of 3"],
          [3, "i.", "Grand child of 3"],
        ]
          .map(
            ([level, marker, text]) =>
              `<p style="mso-list:l0 level${level} lfo1"><span style="${markerStyle}">${marker}<span>\t&nbsp;</span></span>\t${text}</p>`,
          )
          .join("\n");

        expect(wordHtmlToMarkdown(html)).toBe(expected);
      },
    );

    test("normalizes semantic numbered, alphabetic and Roman lists", () => {
      const html = `<ol start="4">
        <li>Item 1</li>
        <li>Item 2<ol type="a"><li>Child of 2</li><li>Child of 2</li></ol></li>
        <li>Item 3<ol style="list-style-type:lower-alpha">
          <li>Child of 3<ol type="i"><li>Grand child of 3</li></ol></li>
        </ol></li>
      </ol>`;

      expect(wordHtmlToMarkdown(html)).toBe(expected);
    });

    test("keeps nested numeric markers ordered and converts symbols to bullets", () => {
      const html = `
        <p style="mso-list:l0 level1 lfo1"><span style="mso-list:Ignore">10.\t</span>Parent</p>
        <p style="mso-list:l0 level2 lfo1"><span style="mso-list:Ignore">11)\t</span>Child</p>
        <p style="mso-list:l0 level3 lfo1"><span style="mso-list:Ignore">·\t</span>Grandchild</p>`;

      expect(wordHtmlToMarkdown(html)).toBe(
        "1. Parent\n   1. Child\n      - Grandchild",
      );
    });
  });

  test("skips empty Word list paragraphs", () => {
    const html = `
      <p style="mso-list:l1 level1 lfo2"><span style="mso-list:Ignore">1.</span> a</p>
      <p style="mso-list:l1 level1 lfo2"><span style="mso-list:Ignore">2.</span></p>`;
    expect(wordHtmlToMarkdown(html)).toBe("1. a");
  });

  test("returns an empty string for empty or non-string input", () => {
    expect(wordHtmlToMarkdown("")).toBe("");
    expect(wordHtmlToMarkdown(null)).toBe("");
  });
});
