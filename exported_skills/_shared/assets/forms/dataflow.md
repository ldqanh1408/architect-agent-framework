# Form Guidance: dataflow

## Class
Page Class: `diagram`

## Purpose
Data flow diagram showing pipelines, sources and sinks.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `mermaid` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `mermaid`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```mermaid
flowchart LR
  Source[External Feed] --> Ingest[Ingestion Service]
  Ingest --> Queue[(Event Queue)]
  Queue --> Processor[Stream Processor]
  Processor --> Sink[(Analytics Store)]
```
