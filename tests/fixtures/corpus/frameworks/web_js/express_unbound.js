import express from "express";
import { makeRouter } from "./lib";

const r = makeRouter();
r.get("/unbound", handler);
express().get("/bound", handler);
