// Whom the owner of the demo shares apps with. What happens on their iPhone happens here by a journey's word
// (../pages/people.tsx; the real one is ../../../people.go).
import type { Need, Person, PersonApp, Phones } from "../api";
import { ago, No, type World } from "./world";

const DAY = 24 * 60 * 60_000;
const CODES = ["7fk2-m9qd", "q4xe-2vtn", "h8ma-w3rc", "p5zd-6kub"];

export class PeopleWorld {
  private is: Person[] = [];

  constructor(private w: World) {}

  all = (): Person[] => this.is.map((p) => ({ ...p, apps: p.apps.map((a) => ({ ...a })) }));
  phones = (): number => this.is.filter((p) => p.phone).length;

  private person(name: string): Person {
    const p = this.is.find((x) => x.id === name || x.name === name);
    if (!p) throw new No(404, "It is not there.");
    return p;
  }
  private app(id: string, p?: Person): PersonApp {
    const a = this.w.phones.apps.find((x) => x.id === id)!;
    const newest = a.newest?.version;
    return { id, name: a.name, state: p?.phone ? "signing" : "none", ...(newest ? { newest } : {}) };
  }

  /** Somebody is shared with already. */
  has(name: string, apps: string[]): Person {
    const p: Person = {
      id: `person-${this.is.length + 1}`,
      name,
      link: `https://ci.example.com/get/${CODES[this.is.length % CODES.length]}`,
      state: "waiting",
      since: ago(0),
      until: ago(-7 * DAY),
      apps: apps.map((id) => this.app(id)),
    };
    this.is.push(p);
    this.w.tell("iphone");
    return p;
  }
  /** What happened on their side. */
  now(name: string, to: Partial<Person>, apps: Partial<PersonApp> = {}, which?: string): void {
    const p = Object.assign(this.person(name), to);
    for (const a of p.apps) if (!which || a.id === which) Object.assign(a, apps);
    this.w.tell("iphone");
  }
  needs(): Need[] {
    return this.is
      .filter((p) => p.state === "asks")
      .map((p) => ({
        kind: "person",
        repo: "",
        title: `${p.name} has a new iPhone`,
        text: `Their ${p.new} waits until you allow it.`,
        link: `/apps/people/${p.id}`,
        at: p.since ?? ago(0),
      }));
  }

  does(
    method: string,
    id: string,
    action: string,
    body: Record<string, unknown>,
    write: (action: string, target: string) => void,
  ): Person | Phones {
    if (method === "POST" && !id) {
      const name = String(body["name"]);
      if (this.is.some((p) => p.name.toLowerCase() === name.toLowerCase()))
        throw new No(409, `Something is shared with a ${name} already. Use another name, or open theirs.`);
      write("share", name);
      const p = this.has(name, body["apps"] as string[]);
      if (body["note"]) p.note = String(body["note"]);
      return p;
    }
    const p = this.person(id);
    if (action === "allow") {
      write(body["yes"] ? "allow iPhone" : "refuse iPhone", p.name);
      if (body["yes"]) {
        this.now(id, { state: "checking", phone: p.new!, since: ago(0) }, { state: "signing" });
        this.w.after(6000, () => this.now(id, { state: "ready" }, { state: "none" }));
      } else this.now(id, { state: "ready" });
      delete p.new;
    } else if (method === "DELETE") {
      write("stop sharing", p.name);
      this.is = this.is.filter((x) => x !== p);
      this.w.tell("iphone");
      return this.w.apps.all();
    } else {
      write("change sharing", p.name);
      if (body["name"]) p.name = String(body["name"]);
      if (body["note"] !== undefined) p.note = String(body["note"]);
      if (body["link"]) this.now(id, { state: "waiting", link: "https://ci.example.com/get/w9hc-4txm", until: ago(-7 * DAY) });
      if (body["apps"]) p.apps = (body["apps"] as string[]).map((x) => p.apps.find((a) => a.id === x) ?? this.app(x, p));
      this.w.tell("iphone");
    }
    return this.all().find((x) => x.id === id)!;
  }
}
