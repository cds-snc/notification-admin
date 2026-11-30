import React, {
  useState,
  useCallback,
  useRef,
  useEffect,
  useLayoutEffect,
} from "react";
import { EditorContent, useEditor } from "@tiptap/react";
import { DOMParser } from "@tiptap/pm/model";
import MenuBar from "./MenuBar";

import Document from "@tiptap/extension-document";
import Paragraph from "@tiptap/extension-paragraph";
import Text from "@tiptap/extension-text";
import Heading from "@tiptap/extension-heading";
import Blockquote from "@tiptap/extension-blockquote";
import BulletList from "@tiptap/extension-bullet-list";
import OrderedList from "@tiptap/extension-ordered-list";
import ListItem from "@tiptap/extension-list-item";
import Bold from "@tiptap/extension-bold";
import Italic from "@tiptap/extension-italic";
import HorizontalRule from "@tiptap/extension-horizontal-rule";
import HardBreak from "@tiptap/extension-hard-break";
import History from "@tiptap/extension-history";

import { EnglishBlock, FrenchBlock } from "./CustomComponents/LanguageNode";
import ConditionalNode from "./CustomComponents/ConditionalNode";
import ConditionalInlineMark from "./CustomComponents/ConditionalInlineNode";
import { RTLBlock } from "./CustomComponents/RTLNode";
import VariableMark from "./CustomComponents/VariableMark";
import MarkdownLink from "./CustomComponents/MarkdownLink";
import BlockquoteMarkdown from "./CustomComponents/BlockquoteMarkdown";
import SmsPlainTextMarkdown, {
  SmsText,
} from "./CustomComponents/SmsPlainTextMarkdown";
import { scanConditionalBodyForClose } from "./CustomComponents/Conditional/MarkdownIt";
import convertVariablesToSpans from "./utils/convertVariablesToSpans";
import { Markdown } from "tiptap-markdown";
import LinkModal from "./LinkModal";
import MenubarShortcut from "./MenubarShortcut";
import { EditorProvider } from "./EditorContext";
import { AnnouncerPlugin } from "./AnnouncerPlugin";
import { shortcuts, translations } from "./localization";
import { wordHtmlToMarkdown } from "./utils/wordPaste";

// Preserve literal backticks when loading and saving email templates. The editor
// has no code mark: parsing backticks would strip them, while the default text
// serializer would add backslashes. Disable that parsing and remove only backtick
// escapes on serialization, retaining the default HTML and other Markdown escaping.
// SMS handles literal text separately through SmsText and SmsPlainTextMarkdown.
const EmailText = Text.extend({
  addStorage() {
    return {
      markdown: {
        serialize(state, node) {
          const start = state.out.length;
          // Retain tiptap-markdown's default HTML and Markdown text escaping.
          state.text(node.text.replace(/</g, "&lt;").replace(/>/g, "&gt;"));
          // state.text doubles literal backslashes before escaping backticks.
          // Remove only the added backtick escape, leaving those pairs intact.
          state.out =
            state.out.slice(0, start) +
            state.out.slice(start).replace(/\\`/g, "`");
        },
        parse: {
          setup(markdownit) {
            // Email has no code mark, so backticks must remain literal text.
            markdownit.disable("backticks");
          },
        },
      },
    };
  },
});

// In TipTap 3, `editor.view` returns a Proxy stub (which is truthy) until the
// underlying ProseMirror view is actually mounted. Accessing most properties on
// that stub — e.g. `dom`, `coordsAtPos`, `posAtDOM` — THROWS:
//   "[tiptap error]: The editor view is not available. Cannot access
//    view['dom']. The editor may not be mounted yet."
// Optional chaining (`editor?.view?.dom`) does NOT protect against this because
// the `.dom` getter on the stub is what throws. Effects can run after the
// editor instance exists but before its view is mounted (timing-dependent,
// which is why this surfaces intermittently on some browsers), so we must guard
// every real view access with this helper.
const isEditorViewMounted = (editor) => {
  if (!editor || editor.isDestroyed) return false;
  try {
    return !!editor.view?.dom;
  } catch {
    return false;
  }
};

const SimpleEditor = ({
  inputId,
  labelId,
  initialContent,
  lang = "en",
  modeInputId,
  initialMode,
  preferenceUpdateUrl,
  csrfToken,
  templateType = "email",
}) => {
  const isSms = templateType === "sms";
  const t = translations[lang] || translations.en;
  const [isLinkModalVisible, setLinkModalVisible] = useState(false);
  const [modalPosition, setModalPosition] = useState({ top: 0, left: 0 });
  const [isMarkdownView, setIsMarkdownView] = useState(
    initialMode === "markdown",
  );
  const [markdownValue, setMarkdownValue] = useState(initialContent || "");
  const pendingMarkdownCaretRef = useRef(null);
  const hasTrackedEditRef = useRef({ rte: false, markdown: false }); // GA: fire editor_content_changed once per mode per page load
  const shortcutHintId = labelId
    ? `${labelId}-shortcut-hint`
    : "rte-shortcut-hint";
  const toolbarShortcutDisplay = shortcuts.toolbarFocusDisplay;
  const localized = translations[lang] || translations.en;
  const shortcutHintTemplate =
    localized.toolbarShortcutHintTemplate ||
    translations.en.toolbarShortcutHintTemplate;
  const shortcutHintText = shortcutHintTemplate.replace(
    "{shortcut}",
    toolbarShortcutDisplay,
  );
  const viewToggleLabels = {
    en: { markdown: "Edit markdown", rte: "Return to rich text" },
    fr: { markdown: "Modifier le Markdown", rte: "Revenir à l'éditeur riche" },
  };
  const viewLabel = viewToggleLabels[lang] || viewToggleLabels.en;
  const toggleLabel = isMarkdownView ? viewLabel.rte : viewLabel.markdown;

  const announcerRef = useRef(null);

  const conditionalLabels = {
    en: {
      prefix: "IF ",
      suffix: " is YES",
      defaultCondition: "variable",
      conditionAriaLabel: "Condition",
    },
    fr: {
      prefix: "SI ",
      suffix: " est OUI",
      defaultCondition: "variable",
      conditionAriaLabel: "Condition",
    },
  };
  const conditionalText = conditionalLabels[lang] || conditionalLabels.en;

  const updateHiddenInputValue = useCallback(
    (value = "") => {
      if (!inputId) return;
      const hiddenInput = document.getElementById(inputId);
      if (!hiddenInput) return;

      hiddenInput.value = value;
      const event = new Event("change", { bubbles: true });
      hiddenInput.dispatchEvent(event);
    },
    [inputId],
  );

  useEffect(() => {
    if (modeInputId) {
      const input = document.getElementById(modeInputId);
      if (input) {
        input.value = isMarkdownView ? "markdown" : "rte";
      }
    }
  }, [isMarkdownView, modeInputId]);

  const editor = useEditor({
    immediatelyRender: false,
    shouldRerenderOnTransaction: true,
    extensions: [
      // Core extensions - required for basic functionality
      Document,
      Paragraph,
      isSms ? SmsText : EmailText,
      HardBreak,
      History,

      // Universal announcer for all nodes and marks
      AnnouncerPlugin(t, announcerRef),

      // Node extensions that match toolbar features - not available in SMS
      ...(!isSms
        ? [
            Heading.configure({
              levels: [1, 2], // Only allow H2 and H3 as shown in toolbar
            }),
            Blockquote.configure({
              content: "block+", // Allow any block content inside blockquotes (paragraphs, lists, etc.)
            }),
            BulletList.configure({
              HTMLAttributes: {
                role: "list",
              },
            }),
            OrderedList.configure({
              HTMLAttributes: {
                role: "list",
              },
            }),
            ListItem,
            HorizontalRule.configure({
              HTMLAttributes: {
                role: "separator",
              },
            }),
          ]
        : []),
      ConditionalNode.configure({
        prefix: conditionalText.prefix,
        suffix: conditionalText.suffix,
        defaultCondition: conditionalText.defaultCondition,
        conditionAriaLabel: conditionalText.conditionAriaLabel,
      }),
      // Mark extensions that match toolbar features - not available in SMS
      ...(!isSms
        ? [
            Bold.configure({
              HTMLAttributes: {
                role: "status",
              },
            }),
            Italic.configure({
              HTMLAttributes: {
                role: "status",
              },
            }),
          ]
        : []),
      ConditionalInlineMark.configure({
        prefix: conditionalText.prefix,
        suffix: conditionalText.suffix,
        defaultCondition: conditionalText.defaultCondition,
        conditionAriaLabel: conditionalText.conditionAriaLabel,
      }),
      VariableMark,
      // Links and language/RTL blocks are not available in SMS
      ...(!isSms
        ? [
            MarkdownLink.configure({
              openOnClick: false,
              HTMLAttributes: {
                class: "link",
              },
            }),
            EnglishBlock.configure({}),
            FrenchBlock.configure({}),
            RTLBlock,
          ]
        : []),
      // Register our Alt+F10 shortcut extension so it only fires when the editor is focused
      MenubarShortcut,

      // Add Markdown extension with paste handling enabled
      Markdown.configure({
        html: true, // Allow HTML in markdown
        tightLists: true, // Use tight list formatting
        tightListClass: "tight", // CSS class for tight lists
        bulletListMarker: "-", // Use - for bullet lists
        linkify: false, // Don't auto-linkify URLs
        breaks: true, // Convert single line breaks to HardBreak nodes (= <br> in email)
        transformPastedText: true, // Transform pasted text to markdown
        transformCopiedText: true, // Transform copied text to markdown
      }),
      // Custom blockquote markdown handling (accept '^' inbound) - not needed in SMS
      // SMS has no formatting extensions, so markdown syntax must render as literal text
      ...(!isSms ? [BlockquoteMarkdown] : [SmsPlainTextMarkdown]),
    ],
    editorProps: {
      attributes: {
        class: "tiptap",
        lang: lang,
        role: "textbox",
        "aria-labelledby": labelId,
        "aria-describedby": `toolbar-liveregion ${shortcutHintId}`,
        "aria-multiline": "true",
      },
      handlePaste: (view, event, slice) => {
        const text = event.clipboardData?.getData("text/plain");
        const html = event.clipboardData?.getData("text/html");
        const richText = !isSms && html ? wordHtmlToMarkdown(html) : "";
        const pastedContent = richText || text;

        if (pastedContent) {
          // Prevent default paste behavior
          event.preventDefault();

          // Normalize pasted blockquote markers: convert leading '>' to '^'
          // for storage/markdown consistency while allowing the RTE to
          // render normal blockquotes via inbound normalization on parse.
          // SMS has no blockquote support, so pasted text is left as-is.
          const normalizedForStorage = isSms
            ? pastedContent
            : pastedContent.replace(/^(\s*)>/gm, "$1^");

          // Use the same markdown conversion logic as the markdown switch handler
          // This ensures pasted markdown is processed consistently
          convertMarkdownToEditorContent(normalizedForStorage, true);

          return true;
        }

        // Return false to allow default paste behavior if no text
        return false;
      },
    },
  });

  const openLinkModal = () => {
    try {
      // Prefer TipTap's view coordsAtPos if available — it's reliable for
      // collapsed selections and complex node structures.
      const sel = editor?.state?.selection;
      if (isEditorViewMounted(editor) && sel) {
        const pos = sel.from;
        const coords = editor.view.coordsAtPos(pos);
        if (coords) {
          const left = coords.left || coords.x;
          const top = (coords.bottom || coords.y) + 8;
          setModalPosition({ top, left });
          setLinkModalVisible(true);
          return;
        }
      }

      const selection = window.getSelection();
      if (selection.rangeCount > 0) {
        const range = selection.getRangeAt(0);

        // Use client rects (works for non-collapsed selections). Prefer the
        // first client rect for start of selection; fallback to bounding rect.
        const clientRects = range.getClientRects();
        let rect =
          clientRects && clientRects.length
            ? clientRects[0]
            : range.getBoundingClientRect();

        // If rect appears empty and selection is collapsed, try expanding
        // the range slightly to get a caret-like rect.
        if (rect?.width === 0 && rect?.height === 0 && selection.isCollapsed) {
          const tempRange = range.cloneRange();
          try {
            if (range.startOffset > 0) {
              tempRange.setStart(range.startContainer, range.startOffset - 1);
            }
            const tempRects = tempRange.getClientRects();
            rect = tempRects && tempRects.length ? tempRects[0] : rect;
          } catch (err) {
            console.error(
              "[SimpleEditor] Error computing temporary rect in openLinkModal:",
              err,
            );
          }
        }

        const left = rect.left || 0;
        const top = (rect.top || 0) + (rect.height || 0) + 6;
        setModalPosition({ top, left });
        setLinkModalVisible(true);
      }
    } catch (err) {
      console.error("openLinkModal: failed to compute selection rect", err);
      // If anything goes wrong computing the rect, fall back to opening
      // the modal roughly in the editor area (center top) so it remains usable.
      try {
        const edRect = isEditorViewMounted(editor)
          ? editor.view.dom.getBoundingClientRect?.()
          : null;
        const left = (edRect?.left || 0) + 20;
        const top = (edRect?.top || 0) + 40;
        setModalPosition({ top, left });
        setLinkModalVisible(true);
      } catch (e) {
        console.error("openLinkModal: fallback failed", e);
        setModalPosition({ top: 80, left: 80 });
        setLinkModalVisible(true);
      }
    }
  };

  // Recompute and set modal position (viewport coords) based on current selection
  const computeModalPosition = () => {
    try {
      const selState = editor?.state?.selection;
      if (isEditorViewMounted(editor) && selState) {
        const pos = selState.from;
        const coords = editor.view.coordsAtPos(pos);
        if (coords) {
          const left = coords.left || coords.x;
          const top = (coords.bottom || coords.y) + 8;
          setModalPosition({ top, left });
          return;
        }
      }

      const selection = window.getSelection();
      if (selection.rangeCount > 0) {
        const range = selection.getRangeAt(0);
        const clientRects = range.getClientRects();
        let rect =
          clientRects && clientRects.length
            ? clientRects[0]
            : range.getBoundingClientRect();
        if (rect?.width === 0 && rect?.height === 0 && selection.isCollapsed) {
          const tempRange = range.cloneRange();
          try {
            if (range.startOffset > 0)
              tempRange.setStart(range.startContainer, range.startOffset - 1);
            const tempRects = tempRange.getClientRects();
            rect = tempRects && tempRects.length ? tempRects[0] : rect;
          } catch (err) {
            console.error(
              "computeModalPosition: tempRange.getClientRects failed",
              err,
            );
          }
        }

        const left = rect.left || 0;
        const top = (rect.top || 0) + (rect.height || 0) + 6;
        setModalPosition({ top, left });
      }
    } catch (err) {
      console.error(
        "[SimpleEditor] Error computing modal position in computeModalPosition:",
        err,
      );
    }
  };

  // While the link modal is visible, update its position on scroll/resize
  // and when selection/editor state changes so it stays attached to the text.
  React.useEffect(() => {
    if (!isLinkModalVisible) return;

    // Initial compute
    computeModalPosition();

    let rafId = null;
    const tick = () => {
      if (rafId) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => computeModalPosition());
    };

    window.addEventListener("scroll", tick, { passive: true });
    window.addEventListener("resize", tick);
    document.addEventListener("selectionchange", tick);
    if (editor) editor.on("transaction", tick);

    return () => {
      window.removeEventListener("scroll", tick);
      window.removeEventListener("resize", tick);
      document.removeEventListener("selectionchange", tick);
      if (editor) editor.off("transaction", tick);
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [isLinkModalVisible, editor]);

  // Set initial content as Markdown after editor is created
  React.useEffect(() => {
    if (!editor || editor.isDestroyed) return;
    // Convert inbound stored caret markers '^' back to '>' so the RTE
    // renders normal blockquotes. We then set the markdownValue to the
    // original stored content (so Markdown view shows '^').
    // SMS has no blockquote support, so caret markers are left untouched.
    const inboundForEditor = isSms
      ? initialContent || ""
      : (initialContent || "").replace(/^(\s*)\^/gm, "$1>");
    editor.commands.setContent(inboundForEditor);
    setMarkdownValue(initialContent || "");
  }, [editor, initialContent]);

  // Intercept Mod-a (Cmd/Ctrl+A) at the DOM capture phase so we can
  // normalize the selection to block boundaries before TipTap/ProseMirror
  // applies its default select-all behavior. This ensures keyboard
  // select-all matches mouse select-all for block toggles.
  // Hopefully tiptap will fix this upstream one day! (https://github.com/ueberdosis/tiptap/issues/6260)
  React.useEffect(() => {
    if (!isEditorViewMounted(editor)) return;
    const dom = editor.view.dom;

    const onCaptureKeyDown = (e) => {
      const isMac = /(Mac|iPhone|iPod|iPad)/i.test(navigator.platform);
      const modKey = isMac ? e.metaKey : e.ctrlKey;
      if (!modKey) return;
      if (e.key === "a" || e.key === "A") {
        if (editor.view && editor.view.composing) return;
        try {
          e.preventDefault();

          // Record whether selection was collapsed before the selectAll
          const prevSel = editor.state.selection;
          const wasCollapsed = prevSel.empty;

          // Let TipTap perform its selectAll, so stored state and behaviours
          // tied to that command remain consistent.
          editor.commands.selectAll();

          // Only run our normalization for keyboard-initiated select-all
          // when the previous selection was collapsed (user hadn't already
          // selected content with mouse) or when the selection becomes the
          // whole document. This avoids clobbering explicit mouse selections.
          const newSel = editor.state.selection;
          const isWholeDoc =
            newSel.from === 0 && newSel.to === editor.state.doc.content.size;

          if (wasCollapsed || isWholeDoc) {
            // Quick nudge hack: shrink selection by one character each side
            // to emulate a user doing Shift+Left then Shift+Right which
            // normalizes some command behavior without heavy coord math.
            try {
              const docSize = editor.state.doc.content.size;
              if (docSize > 2) {
                // shrink to [1, docSize-1]
                editor.commands.setTextSelection({ from: 1, to: docSize - 1 });
                // restore to full doc selection
                editor.commands.setTextSelection({ from: 0, to: docSize });
              }
            } catch (err) {
              console.error("select-all nudge failed", err);
            }
          }
        } catch (err) {
          console.error("onCaptureKeyDown (Mod-a) failed", err);
          // Ignore and allow default behavior to proceed
        }
      }
    };

    dom.addEventListener("keydown", onCaptureKeyDown, true);
    return () => dom.removeEventListener("keydown", onCaptureKeyDown, true);
    // `isMarkdownView` is a dependency because the ProseMirror view is only
    // mounted while the RTE (EditorContent) is rendered. When starting in — or
    // switching to — markdown mode the view is unmounted, so this effect must
    // re-run when the mode changes to (re)attach the listener once the view is
    // available again.
  }, [editor, isMarkdownView]);

  // Update hidden input field when content changes
  React.useEffect(() => {
    if (!editor) return;

    const updateHiddenInput = () => {
      try {
        // Get markdown from TipTap and normalize any leading '>' to '^'
        // for storage so downstream processes see caret markers.
        let markdown = editor.storage.markdown?.getMarkdown() ?? "";
        // Filter out zero-width space separators used to prevent adjacent variables/conditionals from merging
        markdown = markdown.replace(/\u200B/g, "");
        // Unescape serializer-escaped variable markers in link destinations
        // e.g., ](\\(\\(var\\)\\)) -> ](((var)))
        markdown = markdown.replace(/\\\(\\\(([^)]+)\\\)\\\)/g, (m, v) => {
          return `((${v}))`;
        });
        // Convert autolinked mailto forms like <mailto:person@example.com>
        // into explicit markdown links [person@example.com](mailto:person@example.com)
        // This prevents downstream storage using angle-bracket autolinks.
        markdown = markdown.replace(/<mailto:([^>\s]+)>/g, (m, addr) => {
          try {
            // Use the email address as the link text
            return `[${addr}](mailto:${addr})`;
          } catch (e) {
            return m;
          }
        });

        // Convert autolinked URL forms like <https://example.com>
        // into explicit markdown links [https://example.com](https://example.com)
        // This prevents downstream storage using angle-bracket autolinks.
        markdown = markdown.replace(/<(https?:\/\/[^>\s]+)>/g, (m, url) => {
          try {
            // Use the URL as the link text
            return `[${url}](${url})`;
          } catch (e) {
            return m;
          }
        });

        // Clean up HardBreak backslash continuations
        markdown = cleanMarkdownSerialization(markdown);

        // SMS has no blockquote support, so a leading '>' is literal text.
        if (!isSms) {
          markdown = markdown.replace(/^(\s*)>/gm, "$1^");
        }
        updateHiddenInputValue(markdown);
      } catch (error) {
        console.error("Error getting markdown:", error);
      }
    };

    // Track that the user edited content (fire once per mode per page load)
    const trackContentChange = () => {
      if (!hasTrackedEditRef.current.rte && typeof gtag === "function") {
        hasTrackedEditRef.current.rte = true;
        gtag("event", "editor_content_changed", {
          event_category: "Template Editor",
          event_label: "Content change in RTE mode",
          editor_mode: "rte",
        });
      }
    };

    editor.on("update", updateHiddenInput);
    editor.on("update", trackContentChange);
    updateHiddenInput();

    return () => {
      editor.off("update", updateHiddenInput);
      editor.off("update", trackContentChange);
    };
  }, [editor, updateHiddenInputValue]);

  React.useEffect(() => {
    if (isMarkdownView) {
      updateHiddenInputValue(markdownValue);
    }
  }, [isMarkdownView, markdownValue, updateHiddenInputValue]);

  // Clean up markdown serialization artifacts (backslash continuations from HardBreak nodes)
  const cleanMarkdownSerialization = (markdown) => {
    if (!markdown) return markdown;
    // Remove backslash line continuations that the Markdown extension adds
    // for HardBreak nodes (we want plain newlines in storage)
    return markdown.replace(/\\\n/g, "\n");
  };

  // Helper function to convert markdown text to editor content.
  // Used both when pasting markdown and when switching from markdown view.
  // If `insertMode` is true, insert at cursor; otherwise replace all content.
  const convertMarkdownToEditorContent = (markdownText, insertMode = false) => {
    // Handle empty content - need to clear in replace mode
    if (!markdownText) {
      if (!insertMode) {
        editor.commands.clearContent();
      }
      return;
    }

    // Convert caret markers '^' to '>' so the editor renders blockquotes.
    // SMS has no blockquote support, so caret markers are left untouched.
    const convertedForEditor = isSms
      ? markdownText
      : markdownText.replace(/^(\s*)\^/gm, "$1>");

    // Normalize multi-line conditional markers to ensure they start and end
    // on their own paragraph when converting from markdown to rich content.
    const normalizeMarkdownConditionals = (txt) => {
      if (!txt || typeof txt !== "string") return txt;
      const re = /\(\([^?\n)]+\?\?[\s\S]*?\)\)(?!\))/g;
      let out = "";
      let lastIndex = 0;
      let m;
      while ((m = re.exec(txt)) !== null) {
        const start = m.index;
        const end = re.lastIndex;
        const match = m[0];

        // If the conditional is purely inline (no newline), leave it alone
        if (match.indexOf("\n") === -1) {
          // copy through unchanged
          out += txt.slice(lastIndex, end);
          lastIndex = end;
          continue;
        }

        out += txt.slice(lastIndex, start);

        // Ensure a blank line before (only for block conditionals)
        if (out.length === 0) {
          // at start, nothing to do
        } else if (!/\n\s*\n$/.test(out)) {
          if (out.endsWith("\n")) out += "\n";
          else out += "\n\n";
        }

        out += match;

        // Ensure a blank line after (lookahead from original text)
        const after = txt.slice(end);
        const hasBlankAfter = after.length === 0 || /^\s*\n\s*\n/.test(after);
        if (!hasBlankAfter) out += "\n\n";

        lastIndex = end;
      }

      out += txt.slice(lastIndex);
      return out;
    };

    const normalizedForEditor =
      normalizeMarkdownConditionals(convertedForEditor);

    // Auto-fix common heading mistakes where users type `#text` or `##text`
    // without a space after the hash symbols (e.g., `#heading` → `# heading`)
    // Only matches when there's NO space already (so `# heading` is left alone)
    // This only happens during markdown-to-editor conversion, not during typing
    // TODO: When no more templates contain these typos, we can remove this code
    // SMS has no heading support, so leading '#' characters are literal text.
    let fixedHeadingSpacing = normalizedForEditor;
    if (!isSms) {
      // Process ## first to avoid backtracking issues with single #
      fixedHeadingSpacing = fixedHeadingSpacing.replace(
        /^##(?! )(\S)/gm,
        "## $1",
      );
      // Then process single #, but exclude cases where it's followed by another #
      fixedHeadingSpacing = fixedHeadingSpacing.replace(
        /^#(?!#)(?! )(\S)/gm,
        "# $1",
      );
    }

    // SMS text must always go through its markdown parser so literal HTML and
    // entities are preserved as text. Conditionals also require markdown
    // parsing so their custom nodes are created.
    const hasConditionals = /\(\([^?\n)]+\?\?[\s\S]*?\)\)/.test(
      fixedHeadingSpacing,
    );
    const insertParsedContent = () => {
      const parsedHtml = editor.storage.markdown.parser.parse(
        isSms || hasConditionals
          ? fixedHeadingSpacing
          : convertVariablesToSpans(fixedHeadingSpacing),
        { inline: insertMode },
      );
      const container = document.createElement("div");
      container.innerHTML = parsedHtml;
      if (!isSms) {
        // Markdown-it adds a structural newline before tight nested lists.
        // Keep real breaks (<br>) and other whitespace, but not this newline.
        container.querySelectorAll("li > ul, li > ol").forEach((list) => {
          const precedingText = list.previousSibling;
          if (precedingText?.nodeType === Node.TEXT_NODE) {
            precedingText.textContent = precedingText.textContent.replace(
              /\n$/,
              "",
            );
          }
        });
      }
      const content = DOMParser.fromSchema(editor.schema).parseSlice(
        container,
        {
          preserveWhitespace: isSms ? true : "full",
          ...(insertMode ? { context: editor.state.selection.$from } : {}),
        },
      ).content;
      editor.commands.insertContent(content);
    };

    if (insertMode) {
      // For pasting: insert at cursor position
      insertParsedContent();
    } else {
      // For switching from markdown view: replace all content
      editor.commands.clearContent();
      if (isSms) {
        insertParsedContent();
      } else if (hasConditionals) {
        editor.commands.insertContent(fixedHeadingSpacing);
      } else {
        // Convert to spans for efficiency
        const htmlContent = convertVariablesToSpans(fixedHeadingSpacing);
        editor.commands.insertContent(htmlContent);
      }
    }

    // Force editor to re-render by triggering a transaction
    // This ensures all marks and nodes (including conditionals) are properly applied
    editor.view.dispatch(editor.state.tr);

    editor.commands.focus();
  };

  const toggleViewMode = () => {
    if (!editor || editor.isDestroyed) return;

    // Track the mode switch in Google Analytics
    if (typeof gtag === "function") {
      gtag("event", "editor_mode_toggle", {
        event_category: "Template Editor",
        event_label: "Editor Mode Toggle",
        editor_mode: isMarkdownView ? "markdown_to_rte" : "rte_to_markdown",
      });
    }

    if (isMarkdownView) {
      // Switching back from markdown to rich text
      const processedMarkdown = markdownValue || "";
      convertMarkdownToEditorContent(processedMarkdown);
    } else {
      // Switching from rich text to markdown
      let markdown = editor.storage.markdown?.getMarkdown() ?? "";
      // Filter out zero-width space separators used to prevent adjacent variables/conditionals from merging
      markdown = markdown.replace(/\u200B/g, "");
      // Unescape serializer-escaped variable markers in link destinations
      markdown = markdown.replace(/\\\(\\\(([^)]+)\\\)\\\)/g, (m, v) => {
        return `((${v}))`;
      });
      // Convert autolinked mailto forms like <mailto:person@example.com>
      // into explicit markdown links [person@example.com](mailto:person@example.com)
      markdown = markdown.replace(/<mailto:([^>\s]+)>/g, (m, addr) => {
        try {
          return `[${addr}](mailto:${addr})`;
        } catch (e) {
          return m;
        }
      });
      // Convert autolinked URL forms like <https://example.com>
      // into explicit markdown links [https://example.com](https://example.com)
      markdown = markdown.replace(/<(https?:\/\/[^>\s]+)>/g, (m, url) => {
        try {
          return `[${url}](${url})`;
        } catch (e) {
          return m;
        }
      });
      // Clean up HardBreak backslash continuations
      markdown = cleanMarkdownSerialization(markdown);
      // Normalize outgoing markdown to use '^' instead of '>'.
      // SMS has no blockquote support, so a leading '>' is literal text.
      if (!isSms) {
        markdown = markdown.replace(/^(\s*)>/gm, "$1^");
      }
      setMarkdownValue(markdown);
    }

    const nextMode = !isMarkdownView;
    setIsMarkdownView(nextMode);

    if (preferenceUpdateUrl) {
      fetch(preferenceUpdateUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ mode: nextMode ? "markdown" : "rte" }),
      }).catch((err) => {
        console.error("Failed to update editor preference:", err);
      });
    }
  };

  const updateMarkdownContent = (value) => {
    setMarkdownValue(value);
    if (!hasTrackedEditRef.current.markdown && typeof gtag === "function") {
      hasTrackedEditRef.current.markdown = true;
      gtag("event", "editor_content_changed", {
        event_category: "Template Editor",
        event_label: "Content change in markdown mode",
        editor_mode: "markdown",
      });
    }
  };

  useLayoutEffect(() => {
    const pending = pendingMarkdownCaretRef.current;
    if (pending) {
      pending.textarea.setSelectionRange(pending.position, pending.position);
      pendingMarkdownCaretRef.current = null;
    }
  }, [markdownValue]);

  const onMarkdownPaste = (event) => {
    if (isSms) return;

    const html = event.clipboardData?.getData("text/html");
    const markdown = html ? wordHtmlToMarkdown(html) : "";
    if (!markdown) return;

    event.preventDefault();
    const textarea = event.currentTarget;
    const { value, selectionStart, selectionEnd } = textarea;
    const pastedContent = markdown.replace(/^(\s*)>/gm, "$1^");
    const nextValue =
      value.slice(0, selectionStart) +
      pastedContent +
      value.slice(selectionEnd);
    const caret = selectionStart + pastedContent.length;
    if (nextValue === markdownValue) {
      textarea.setSelectionRange(caret, caret);
    } else {
      pendingMarkdownCaretRef.current = { textarea, position: caret };
    }
    updateMarkdownContent(nextValue);
  };

  const onMarkdownKeyDown = (event) => {
    if (event.altKey && event.key === "F10") {
      event.preventDefault();
      event.stopPropagation();

      const toolbar = editor?.rteToolbar;
      if (toolbar) {
        toolbar.dispatchEvent(
          new CustomEvent("rte-request-focus", { bubbles: true }),
        );
      }
    }
  };

  // Feature flag: show a single context-aware conditional button in the toolbar.
  // When false, show separate block/inline conditional buttons.
  const useUnifiedConditionalButton = false;
  const editorReady = editor && !editor.isDestroyed;

  return (
    <EditorProvider lang={lang}>
      <div className="editor-wrapper">
        <span id={shortcutHintId} className="sr-only">
          {shortcutHintText}
        </span>
        {editorReady && (
          <MenuBar
            editor={editor}
            openLinkModal={openLinkModal}
            onToggleMarkdownView={toggleViewMode}
            isMarkdownView={isMarkdownView}
            toggleLabel={toggleLabel}
            useUnifiedConditionalButton={useUnifiedConditionalButton}
            templateType={templateType}
          />
        )}
        <div className="editor-content" aria-busy={!editorReady}>
          <div
            ref={announcerRef}
            data-testid={`${labelId}-cursor-announcer`}
            className="sr-only"
            aria-live="polite"
            aria-atomic="true"
          ></div>
          {isMarkdownView ? (
            <textarea
              disabled={!editorReady}
              value={markdownValue}
              onChange={(event) => updateMarkdownContent(event.target.value)}
              onPaste={onMarkdownPaste}
              onKeyDown={onMarkdownKeyDown}
              className="markdown-view"
              aria-describedby={shortcutHintId}
              aria-label={viewLabel.markdown}
              spellCheck="false"
              data-testid="template-content"
            ></textarea>
          ) : editorReady ? (
            <EditorContent editor={editor} data-testid="rte-editor" />
          ) : null}
        </div>
        {editorReady && (
          <LinkModal
            editor={editor}
            isVisible={isLinkModalVisible}
            position={modalPosition}
            onClose={() => {
              setLinkModalVisible(false);
            }}
            onSavedLink={() => {}}
          />
        )}
      </div>
    </EditorProvider>
  );
};

export default SimpleEditor;
