// src/api/reminders.ts
import { apiFetch } from "../utils/api";

/** Turns reminder emails off using the token from an email; no login needed. */
export async function unsubscribeFromReminders(token: string): Promise<void> {
  // "raw": the response is a 204 with no body to parse.
  await apiFetch("/reminders/unsubscribe/", {
    method: "POST",
    body: JSON.stringify({ token }),
    skipAuth: true,
    responseType: "raw",
  });
}
