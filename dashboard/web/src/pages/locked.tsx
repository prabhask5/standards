import { useState } from "preact/hooks";
import { Door, OPENS } from "../keypad";
import { lockState, unlock } from "../lock";
import { keys } from "../passkey";
import { useTries } from "./gate";

/** The lock of this device, over everything. It looks at the passcode itself, so it opens with no signal. */
export function Locked({ open }: { open: () => void }) {
  const kept = lockState();
  const { tried, busy, send } = useTries(Math.max(0, ((kept?.until ?? 0) - Date.now()) / 1000));
  const [right, setRight] = useState(false);
  const opens = () => {
    setRight(true);
    window.setTimeout(open, OPENS());
  };
  return (
    <Door
      {...{ tried, busy, right }}
      digits={kept?.digits ?? 0}
      send={(code) => void send(() => unlock(code).then(opens))}
      passkey={kept?.passkey && keys.can() ? () => void send(() => keys.here().then(opens)) : undefined}
    />
  );
}
