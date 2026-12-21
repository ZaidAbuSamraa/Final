"use client";

import { useEffect, useState } from "react";

// The reviewer name is recorded in the audit trail for every human action. It is a display name for
// this demo (the dashboard itself is protected by the API key held by the server-side proxy).
const KEY = "reviewer-name";
const EVENT = "reviewer-changed";

export function getReviewer(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem(KEY) ?? "";
}

export function setReviewer(name: string) {
  window.localStorage.setItem(KEY, name);
  window.dispatchEvent(new Event(EVENT));
}

export function useReviewer(): string {
  const [name, setName] = useState("");
  useEffect(() => {
    const update = () => setName(getReviewer());
    update();
    window.addEventListener(EVENT, update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener(EVENT, update);
      window.removeEventListener("storage", update);
    };
  }, []);
  return name;
}

/** Fires when data may have changed (after an action), so badges and lists refresh. */
export const DATA_EVENT = "data-changed";
export function notifyDataChanged() {
  window.dispatchEvent(new Event(DATA_EVENT));
}
