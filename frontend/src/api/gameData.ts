// src/api/gameData.ts
import type { FetchInfoResponse, LoginPayload } from "../types";
import { apiFetch } from "../utils/api";

/** The bootstrap payload: player/character/timer/login-state/settings state. */
export function fetchInfo(): Promise<FetchInfoResponse> {
  return apiFetch<FetchInfoResponse>("/fetch_info/");
}

/** Counts an already-open tab as a visit once the player's day has rolled over. */
export function recordVisit(): Promise<LoginPayload> {
  return apiFetch<LoginPayload>("/me/record_visit/", { method: "POST" });
}

/** Tells the server today's welcome message has been shown, so no device repeats it. */
export async function markLoginMomentSeen(): Promise<void> {
  // "raw": the response is a 204 with no body to parse.
  await apiFetch("/me/login_moment_seen/", { method: "POST", responseType: "raw" });
}
