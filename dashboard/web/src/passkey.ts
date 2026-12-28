// Passkeys, as the browser makes and uses them. What it answers goes to the server, which looks at it (../../passkey.go).
import { call, type Passkey } from "./api";
import type { Session } from "./pages/gate";

interface Ask {
  challenge: string;
  host: string;
  name: string;
  user: string;
  algorithms: number[];
  known: string[];
}

const bytes = (text: string) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const text = (b: ArrayBuffer) =>
  btoa(String.fromCharCode(...new Uint8Array(b)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");

/** The device's own part. The demo puts itself in its place: it asks no device for anything. */
export const keys = {
  /** Whether this browser can have one. */
  can: () => "PublicKeyCredential" in window && window.isSecureContext,
  make: async (ask: Ask): Promise<unknown> => {
    const made = (await navigator.credentials.create({
      publicKey: {
        challenge: bytes(ask.challenge),
        rp: { id: ask.host, name: ask.name },
        user: { id: bytes(ask.user), name: ask.name, displayName: ask.name },
        pubKeyCredParams: ask.algorithms.map((alg) => ({ type: "public-key", alg })),
        excludeCredentials: ask.known.map((id) => ({ type: "public-key", id: bytes(id) })),
        // (found by the address alone: the page knows nobody before they are in)
        authenticatorSelection: { residentKey: "required", userVerification: "required" },
        attestation: "none",
      },
    })) as PublicKeyCredential;
    const said = made.response as AuthenticatorAttestationResponse;
    return { client: text(said.clientDataJSON), attestation: text(said.attestationObject) };
  },
  /** Only whether the owner is there: the lock of a device that has no signal asks nobody else. */
  here: async (): Promise<unknown> =>
    navigator.credentials.get({ publicKey: { challenge: crypto.getRandomValues(new Uint8Array(32)), userVerification: "required" } }),
  use: async (ask: Ask): Promise<unknown> => {
    const used = (await navigator.credentials.get({
      publicKey: { challenge: bytes(ask.challenge), rpId: ask.host, userVerification: "required" },
    })) as PublicKeyCredential;
    const said = used.response as AuthenticatorAssertionResponse;
    return {
      id: text(used.rawId),
      client: text(said.clientDataJSON),
      data: text(said.authenticatorData),
      signature: text(said.signature),
    };
  },
};

/** Whoever closes the device's own question has not made a mistake: nothing is said then. */
export const waved = (e: unknown) => e instanceof DOMException && (e.name === "NotAllowedError" || e.name === "AbortError");

const ask = () => call<Ask>("POST", "passkeys/ask");
export async function addPasskey(): Promise<Passkey[]> {
  const it = await ask();
  let made: unknown;
  try {
    made = await keys.make(it);
  } catch (e) {
    if (e instanceof DOMException && e.name === "InvalidStateError") throw new Error("This device has a passkey for standards already.");
    throw e;
  }
  return call("POST", "passkeys", { challenge: it.challenge, made });
}
export async function enterWithPasskey(): Promise<Session> {
  const it = await ask();
  return call("POST", "session/passkey", { challenge: it.challenge, used: await keys.use(it) });
}
