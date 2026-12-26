// What Cloudflare runs: the webhook (worker.js), and beside it the way get's Worker has something signed. Only a
// Worker of the same account can call that, so it needs no key.
import { WorkerEntrypoint } from "cloudflare:workers";
import worker, { signing } from "./worker.js";

export default worker;

export class Signing extends WorkerEntrypoint {
  /** Has the iPhone apps that are due signed at once; which they are is worked out there. */
  async start() {
    console.log(await signing(this.env));
  }
}
