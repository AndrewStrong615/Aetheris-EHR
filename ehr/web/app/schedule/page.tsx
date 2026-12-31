"use client";
// Until 2026-12-31 a page of its own; its rows are on the one patient list now. Old links and bookmarks still arrive.
import { useEffect } from "react";
import { oldPage } from "@/lib/api";
export default function Old() { useEffect(() => oldPage("show=day"), []); return null; }
