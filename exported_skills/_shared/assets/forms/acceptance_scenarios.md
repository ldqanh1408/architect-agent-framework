# Form Guidance: acceptance_scenarios

## Class
Page Class: `verification`

## Purpose
Executable Gherkin acceptance criteria and scenario tests.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `gherkin` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `gherkin`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```gherkin
Feature: User Account Management

  Scenario: Successfully activate pending account
    Given an account exists with status "Pending"
    When the administrator executes the approve command
    Then the account status transitions to "Active"
    And a notification event is published
```
