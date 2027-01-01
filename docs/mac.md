# Your own Mac

Whether a web app feels right on an iPhone, or how an iPhone app looks at a step of its demo, shows on an iPhone. With standards your agents have simulated ones on your own Mac, from wherever they work: another computer, a devbox, a chat on claude.ai. It needs a Mac with Xcode and the [dashboard](dashboard.md), and no membership of Apple's.

Nothing goes to your Mac but by its word, `mymac`, and what has this word goes nowhere else.

**CI never uses it.** It is no runner of GitHub's, a run that asks for it is refused, and nothing waits for it to be awake. It is for looking and trying: what agents and you check by hand.

## Connecting it

On the dashboard: **Settings → Your Mac → Connect a Mac**. It shows one line for the Mac's Terminal, good once and for ten minutes. The line says what it gives away and asks, checks Xcode, its licence and the iOS of the Simulator (which it downloads after a yes, about 8 GB), and connects. Then everything is tried, and the dashboard shows it as it goes: the lock, Node and pnpm, an iPhone, a page in its Safari, a tap.

- **It calls the dashboard; nothing calls it.** No port is open but on the Mac's own localhost.
- **It starts again** after a login or a restart, and updates itself from the standard's repository.
- **All of it is in `~/.standards-mac`**, beside one login item. The same line with `remove` (`curl -fsSL https://<dashboard>/hooks/mac | sh -s remove`), or **Disconnect** on the dashboard, takes all of it away.

## What may be asked for

The Mac itself has this list and refuses everything else, whoever asks. There is no way to give it another command.

| `standards machine run mymac -- …` | |
|---|---|
| `iphone on` | This checkout's own iPhone. Every command below turns it on by itself |
| `iphone open ADDRESS` | An address of localhost, or a public one with https, in Safari; or a link into the session's own app |
| `iphone open ADDRESS --home-screen` | The same page as an app of the Home Screen: added there as one does it by hand (Share, *Add to Home Screen*), and opened from there |
| `iphone tap "Add"`, `tap "#id"`, `tap X Y` | By its label, by its accessibility identifier, or a place. A label is waited for |
| `iphone type "Text"` | Into the field that was tapped |
| `iphone swipe up\|down\|left\|right`, `swipe X Y X2 Y2`, `iphone home` | |
| `iphone day`, `night`, `text SIZE`, `motion less\|full` | As in the iPhone's Settings (`large`, `accessibility-large` …) |
| `iphone signal off\|on` | A simulated iPhone has no switch for it. What it would talk to goes instead: the session's servers there end, and come back with `on`; an app that is opened now reaches nothing |
| `iphone picture FILE.png`, `record FILE.mp4 [SECONDS]` | The file comes here. A recording goes on while the next commands tap: start it in the background |
| `iphone screen` | What is on the screen, in words: each thing with its label, value, identifier and place |
| `[NAME=VALUE …] pnpm …`, `npm …`, `node …` | In a copy of the checkout there, with the Node and the pnpm the checkout names (`.node-version`, `packageManager`) |
| `--serve PORT -- pnpm dev` | The same, and stays: the command ends once `localhost:PORT` answers there, and `PORT` is in its environment. It must listen on localhost |
| `iphone app build` | The repository's [iPhone app](iphone.md), for the Simulator |
| `iphone app open [STEP] [--still]`, `close` | At a step of its demo |
| `iphone app notice TITLE TEXT [LINK]` | A notification, as its server would send it |
| `iphone app tests [ScreenTests/Class/test]` | Its tests on its iPhone |
| `iphone app log`, `crashes` | What it said in the last ten minutes, and why it crashed |

| | |
|---|---|
| `standards iphone open [STEP] --on mymac [--picture FILE]` | Build, open and photograph, in one |
| `standards machine show mymac PORT` | `localhost:PORT` of this computer at the same address on the Mac and in its iPhone, until it is stopped: pages, files, streams and WebSockets. `--at` takes another port there. Several can run at once, each for a port of its own |
| `standards machine open mymac PORT` | The other way round: a server of this session there, here |
| `standards machine get mymac PATH …` | Files of the copy there |
| `standards machine start mymac`, `follow mymac [N]`, `stop mymac [N]` | Whether it is there, and what keeps it from working now; what a command prints; the end of one, or of everything of this checkout there |

- **Each checkout has its own folder and its own iPhone**, and sees nothing of another's. The iPhones you made yourself are never touched.
- **When it cannot be now, it waits in line** and says for what: all iPhones are in use, the Mac sleeps, is paused, on battery. It begins by itself; the place is kept for ten minutes while nobody asks, and the same command goes on with it. `--no-wait` ends with 3 instead, and leaves nothing in line.
- **An iPhone nobody used for ten minutes is turned off**, and the next command turns it on again. What a session left goes a day after its last command.
- **Only your own repositories** can use it: a session shows that it may write to one, as for [any machine](machines.md). You can take each of them out.

## What the Simulator cannot show

How a haptic or a real gesture feels, the camera, Live Activities on the Lock Screen of a phone in a pocket, a push through Apple, speed on a real iPhone. A widget is built and can be put on the Home Screen by tapping, as on a phone.

## The lock

The code of an app is its authors', and that of its packages is somebody else's. macOS keeps it in (`sandbox-exec`): it reads no file of yours and nothing of your Keychain, writes only in its session's folder, starts no program outside, and reaches only npm's registry and localhost. It shares one thing with your own programs: the folders in `/tmp` where pnpm keeps its locks (a pnpm of yours may wait a moment for one there, and nothing else is in them). macOS does not tell it which files change, because it would tell of yours too: a development server looks at its own folder every two seconds instead, so what you save shows a moment later. A package's install script is under the same lock, and so is Git when it writes the checkout.

**Each time the bridge starts, it tries every way out itself**, by the same call that runs an app: reading a file of yours, through another program, by a link in place of its folder, a login item, the Keychain, the internet, another app. When one works, nothing is done on the Mac, the dashboard says so and you are notified.

**An iPhone app** runs in the Simulator as you, and macOS has no lock of its own for that. standards builds it under a lock, puts a library into the app and everything of it that runs by itself, and that library has the kernel lock it in before its first line runs. The same ways out are tried from inside before the first app is opened. Because this is standards' and not Apple's, iPhone apps have a switch of their own, off at first, which only turns at the Mac: `~/.standards-mac/mac iphone-apps on`.

What it does not close: an app and a page may talk to the internet over https (an iPhone app has a server), and so can send away what they were given. They were given nothing of yours. Safari can be led to an address in your home network by a page; the bridge looks at the address before and after each picture, and gives none of such a page.

## What you see

**Machines → Your Mac** on the dashboard has everything that happens there: whether it is awake, its battery, memory and disk; each iPhone that is on, live, to look at large; every command with who asked, how long it runs and what it prints; who waits; and the past week by repository. You can stop one command or all, turn an iPhone off, pause (and let what runs finish), and move or take out who waits. **Settings → Your Mac** has how many iPhones at once, how many GB of the disk standards may take, whether it works on battery, which repositories may use it, the list, the checks, and the end of it.

At the limit of its disk, what nobody uses goes first: what ended sessions left, then the copies that were not used for longest. Their next command sends the checkout again and builds anew. Where all of it is in use, the command that fills it is stopped and says so, and new ones wait.

**What happened** there is one list, a week long and ten to a page: the commands, and what the Mac did by itself (an iPhone went on or off, it slept, it updated itself, somebody paused it). What runs and who waits is first. A command opens what it printed. An older page stands still while more happens.

- A new version comes by itself. One that would do **more** than the one before does no more until you say yes on the dashboard, and it can add only what a version of standards has.
- You are notified when it does nothing until you mend something, and when a version waits for your yes. Not when it sleeps.
- An app of yours can do the same over the [API](dashboard.md); only a signed-in browser can connect a Mac, say yes to more, or change who may use it.

It costs nothing. While something runs on it the Mac stays awake, its commands run at a low priority, and no window opens.
