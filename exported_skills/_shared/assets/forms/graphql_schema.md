# Form Guidance: graphql_schema

## Class
Page Class: `api_contract`

## Purpose
GraphQL schema definition with queries, mutations and types.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `graphql` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `graphql`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```graphql
type Item {
  id: ID!
  title: String!
  createdAt: String!
}

type Query {
  getItem(id: ID!): Item
  listItems(limit: Int): [Item!]!
}

type Mutation {
  createItem(title: String!): Item!
}
```
