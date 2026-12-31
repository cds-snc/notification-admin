/// <reference types="cypress" />

import { getServiceID } from "../../../support/utils";

describe("Skip Links Accessibility", () => {
  const pages = [
    { url: `/`, name: "Home" },
    { url: `/sign-in`, name: "Sign in" },
    { url: `/register`, name: "Register" },
    { url: `/features`, name: "Features" },
  ];

  pages.forEach(({ url, name }) => {
    it(`${name} page has functioning skip link`, () => {
      cy.visit(url);

      // Check that skip link exists
      cy.get('a[href*="#main_content"]').should("exist").as("skipLink");

      // Verify skip link is accessible and has appropriate text
      cy.get("@skipLink")
        .should("be.visible")
        .should("contain.text", "Skip")
        .should("have.attr", "href");

      // Get the target ID from href
      cy.get("@skipLink")
        .invoke("attr", "href")
        .then((href) => {
          const targetId = href.replace("#", "");

          // Verify target element exists
          cy.get(`#${targetId}, #main_content, main, [role="main"]`)
            .should("exist")
            .as("mainContent");
        });

      // Test keyboard navigation functionality
      cy.get("body").press(Cypress.Keyboard.Keys.TAB); // First tab should focus skip link
      cy.focused().should("contain.text", "Skip");

      // Test that clicking/activating skip link moves focus
      cy.get("@skipLink").click();

      // Verify focus moved to main content area
      cy.focused().should("satisfy", ($el) => {
        return (
          $el.is('#main_content, #main-content, main, [role="main"]') ||
          $el.closest('#main_content, #main-content, main, [role="main"]')
            .length > 0
        );
      });

      describe("Service header layout", () => {
        beforeEach(() => {
          cy.login();
          cy.visit(`/services/${getServiceID("CYPRESS")}`);
        });

        [320, 768, 1024, 1440].forEach((width) => {
          it(`keeps the service name aligned at ${width}px, including when the skip link is focused`, () => {
            cy.viewport(width, 900);
            const checkAlignment = () => {
              cy.get(".app-header-service").then(($service) => {
                cy.get("#main_content main").then(($main) => {
                  const main = $main[0];
                  const mainTextLeft = main.getBoundingClientRect().left + parseFloat(getComputedStyle(main).paddingLeft);
                  expect($service[0].getBoundingClientRect().left).to.be.closeTo(mainTextLeft, 1);
                });
              });
            };

            checkAlignment();
            cy.get("body").press(Cypress.Keyboard.Keys.TAB);
            cy.focused().should("have.attr", "href", "#main_content").and("be.visible");
            cy.focused().then(($skipLink) => {
              cy.get(".app-header-home").then(($home) => {
                expect($skipLink[0].getBoundingClientRect().bottom).to.be.at.most($home[0].getBoundingClientRect().top);
              });
            });
            checkAlignment();
            cy.focused().click();
            cy.focused().should("have.id", "main_content");

            cy.get(".app-header-main").then(($header) => {
              const headerBounds = $header[0].getBoundingClientRect();
              const navLeft = $header.find("nav")[0].getBoundingClientRect().left;
              cy.get(".app-header-service > span").first().invoke("text", "LongServiceName".repeat(30));
              cy.get(".app-header-service").then(($service) => {
                expect($service[0].getBoundingClientRect().top).to.be.at.least(headerBounds.bottom);
                expect($header[0].getBoundingClientRect().height).to.equal(headerBounds.height);
                expect($header.find("nav")[0].getBoundingClientRect().left).to.equal(navLeft);
              });
            });
            checkAlignment();
            cy.document().then((doc) => {
              expect(doc.documentElement.scrollWidth).to.be.at.most(doc.documentElement.clientWidth);
            });
          });
        });
      });
    });
  });

  it("Skip link appears early in tab order", () => {
    cy.visit(`/`);

    // Start from body and tab through first few elements
    cy.get("body").press(Cypress.Keyboard.Keys.TAB);

    // First or second focusable element should be skip link
    cy.focused().then(($focused) => {
      if (!$focused.text().toLowerCase().includes("skip")) {
        cy.get("body").press(Cypress.Keyboard.Keys.TAB);
        cy.focused().should("contain.text", "Skip");
      }
    });
  });

  it("Skip link is visually hidden by default but visible on focus", () => {
    cy.visit(`/`);

    cy.get('a[href*="#main_content"]').as("skipLink");

    // Skip link should be visually hidden initially or positioned off-screen
    cy.get("@skipLink").should("satisfy", ($el) => {
      const computedStyle = window.getComputedStyle($el[0]);
      // Check for common hiding techniques
      return (
        computedStyle.position === "absolute" ||
        computedStyle.opacity === "0" ||
        computedStyle.height === "1px" ||
        computedStyle.overflow === "hidden" ||
        $el.hasClass("sr-only") ||
        $el.hasClass("visually-hidden") ||
        $el.hasClass("skiplink")
      );
    });

    // When focused, skip link should become visible
    cy.get("@skipLink").focus();
    cy.get("@skipLink").should("be.visible");
  });
});
