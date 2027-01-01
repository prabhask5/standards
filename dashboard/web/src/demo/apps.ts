// The owner's iPhone in the demo: what it has of each app, and how it gets one. iOS itself is drawn, and nothing is
// installed (../pages/apps.tsx; the real one is ../../../shelf.go).
import type { AppPreview, OnThis, Phone, PhoneApp, Phones } from "../api";
import { ago, No, type World } from "./world";

/** What iOS asks over everything. */
export interface Question {
  title: string;
  text?: string;
  no: string;
  yes: string;
}

export class AppsWorld {
  /** Whether the demo is on an iPhone, and which one that is. */
  iphone = window.matchMedia("(max-width: 56.24rem), (max-width: 999px) and (max-height: 500px) and (pointer: coarse)").matches;
  this = "phone-1";
  private gets = new Map<string, OnThis>();
  /** Puts iOS's question on the screen. */
  asks: (q: Question) => Promise<boolean> = () => Promise.resolve(true);

  constructor(private w: World) {}

  private on(a: PhoneApp, pull: number): OnThis | undefined {
    if (!this.iphone || !this.this) return undefined;
    const now = this.gets.get(`${a.id} ${pull}`);
    if (now) return now;
    if (pull)
      return this.w.previews.get(`${a.repo}/${pull}`)?.state === "installed"
        ? { state: "has", version: "0.0.0", newer: false }
        : { state: "none", newer: false };
    const has = a.installed.find((h) => h.phone === this.this);
    return has
      ? { state: "has", version: has.version, newer: has.newer, ...(has.ends ? { ends: has.ends } : {}) }
      : { state: "none", newer: false };
  }

  /** An app as the page is told of it. */
  app(a: PhoneApp): PhoneApp {
    const here = this.on(a, 0);
    const previews = a.previews.flatMap((p): AppPreview[] => {
      const is = this.w.previews.get(`${a.repo}/${p.pull}`);
      if (!is || is.state === "none") return [];
      const on = this.on(a, p.pull);
      return [
        {
          pull: p.pull,
          title: p.title,
          at: p.at,
          ready: is.state === "ready" || is.state === "installed",
          ...(is.size ? { size: is.size } : {}),
          ...(is.making ? { making: is.making } : {}),
          ...(is.trouble ? { trouble: is.trouble } : {}),
          open: "com.example.preview://",
          ...(on ? { here: on } : {}),
        },
      ];
    });
    return { ...a, previews, ...(here ? { here } : {}) };
  }
  all(): Phones {
    const p = this.w.phones;
    return {
      ...p,
      people: this.w.people.all(),
      used: p.phones.length + this.w.people.phones(),
      ...(this.iphone && this.this ? { this: this.this } : {}),
      apps: p.apps.map((a) => this.app(a)),
    };
  }

  /** Install was pressed: iOS asks, fetches it, and puts it on the Home Screen. */
  install(id: string, pull: number): { link: string } {
    const a = this.w.phones.apps.find((x) => x.id === id);
    if (!a) throw new No(404, "It is not there.");
    const key = `${id} ${pull}`;
    const at = (h?: OnThis) => {
      if (h) this.gets.set(key, h);
      else this.gets.delete(key);
      this.w.tell("iphone");
    };
    const was = this.on(a, pull) ?? { state: "none", newer: false };
    at({ ...was, state: "asked" });
    const name = pull ? `${a.name} #${pull}` : a.name;
    void this.asks({ title: `“ci.example.com” would like to install “${name}”`, no: "Cancel", yes: "Install" }).then((yes) => {
      if (!yes) return at();
      for (let i = 1; i <= 8; i++) this.w.after(i * 350, () => at({ ...was, state: "sending", share: i / 8 }));
      this.w.after(3300, () => at({ ...was, state: "finishing", share: 1 }));
      this.w.after(5200, () => {
        this.gets.delete(key);
        if (pull) this.w.previews.get(`${a.repo}/${pull}`)!.state = "installed";
        else this.has(a.repo);
        at();
      });
    });
    return { link: "" };
  }
  /** iOS asked for nothing after Install was pressed. */
  stuck(repo: string): void {
    const a = this.w.app(repo);
    this.gets.set(`${a.id} 0`, { ...this.on(a, 0)!, state: "stuck" });
    this.w.tell("iphone");
  }

  /** This iPhone has the newest version of an app. */
  has(repo: string): void {
    const a = this.w.app(repo);
    this.gets.delete(`${a.id} 0`);
    const phone = this.w.phones.phones.find((p) => p.id === this.this)!;
    const now = {
      phone: phone.id,
      name: phone.name,
      version: a.newest!.version,
      since: ago(0),
      newer: false,
      ...(a.newest!.ends ? { ends: a.newest!.ends } : {}),
    };
    a.installed = [...a.installed.filter((h) => h.phone !== phone.id), now];
    this.w.tell("iphone");
  }

  /** The browser wants to add the iPhone it is on: the profile is offered, and the rest goes by itself. */
  invite(): { profile: string; until: string } {
    return { profile: "https://ci.example.com/hooks/apps/add/FAKE-invitation", until: ago(-30 * 60_000) };
  }
  adds(name = "iPhone 18 Pro"): void {
    const p: Phone = { id: `phone-${this.w.phones.phones.length + 1}`, name, state: "new", added: ago(0), seen: ago(0), ios: "27.2" };
    this.w.phones.phones.push(p);
    this.w.phones.page ||= "https://ci.example.com/apps";
    this.this = p.id;
    this.w.tell("iphone");
    const to = (state: Phone["state"], ms: number) => this.w.after(ms, () => ((p.state = state), this.w.tell("iphone")));
    to("signing", 2500);
    to("ready", 6500);
  }

  change(id: string, method: string, body: Record<string, unknown>): Phones {
    const all = this.w.phones;
    const p = all.phones.find((x) => x.id === id);
    if (!p) throw new No(404, "It is not there.");
    if (method === "DELETE") {
      all.phones = all.phones.filter((x) => x !== p);
      for (const a of all.apps) a.installed = a.installed.filter((h) => h.phone !== id);
      for (const it of this.w.previews.values()) if (it.state === "installed") it.state = "ready";
      if (this.this === id) this.this = "";
    } else {
      if (body["name"]) {
        p.name = String(body["name"]);
        for (const a of all.apps) for (const h of a.installed) if (h.phone === id) h.name = p.name;
      }
      if (body["this"]) this.this = id;
    }
    this.w.tell("iphone");
    return this.all();
  }
}
