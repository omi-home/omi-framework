// Probe use case: refresh one subscription's quota, today's error wording.
import { loadSettings, probe } from "../api/quota_api.js";

export async function loadQuota() { return loadSettings(); }

export async function probeAccount(name, csrf) {
  try {
    await probe(name, csrf);
    return { ok: true, error: null };
  } catch (e) {
    return { ok: false, error: e.message || "Probe failed" };
  }
}
