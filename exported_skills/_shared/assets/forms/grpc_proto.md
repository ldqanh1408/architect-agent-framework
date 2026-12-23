# Form Guidance: grpc_proto

## Class
Page Class: `api_contract`

## Purpose
gRPC Protocol Buffer interface definitions and RPC service methods.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `protobuf` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `protobuf`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```protobuf
syntax = "proto3";

package api.v1;

service ItemService {
  rpc GetItem (GetItemRequest) returns (ItemResponse);
}

message GetItemRequest {
  string item_id = 1;
}

message ItemResponse {
  string item_id = 1;
  string title = 2;
}
```
