# Form Guidance: design_system_a11y

## Class
Page Class: `mechanism`

## Purpose
Design system token bindings and WCAG accessibility rules.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `css` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `css`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```css
:root {
  --color-primary: #0055ff;
  --color-background: #ffffff;
  --color-text: #111111;
  --focus-ring: 2px solid #0055ff;
}

:focus-visible {
  outline: var(--focus-ring);
  outline-offset: 2px;
}
```
