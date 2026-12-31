package main

import (
	"cmp"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"path"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

// What the owner does with machines on the page (docs/dashboard.md): he runs a command, on the machine that is there or
// on a new one, reads what it prints, and gets what it left. The machine is told as any agent tells one (line.go).

// CommandIn is a command to run.
type CommandIn struct {
	Repo    string   `json:"repo"`
	Branch  string   `json:"branch,omitempty"` // the default one unless it is said
	System  string   `json:"system" one:"linux,macos"`
	Command string   `json:"command"`
	Keep    []string `json:"keep,omitempty"` // files and folders to have once it has ended
	Tell    bool     `json:"tell,omitempty"` // a notice when it has
	New     bool     `json:"new,omitempty"`  // a machine of its own, also where one is there
	On      string   `json:"on,omitempty"`   // github, or the name of a connected service; which suits unless it is said
	Long    bool     `json:"long,omitempty"` // it may take longer than a machine of GitHub's stays
}

// CommandAt is where it runs.
type CommandAt struct {
	Repo   string `json:"repo"`
	Run    int64  `json:"run"`
	Number int    `json:"number"`
	New    bool   `json:"new"` // the machine was asked for with it
}

// Command is one as the page shows it.
type Command struct {
	Number  int       `json:"number"`
	Run     string    `json:"run"`
	State   string    `json:"state" one:"waits,runs,passed,failed,stopped"`
	Code    int       `json:"code"` // its exit code, once it has one
	Began   time.Time `json:"began"`
	Seconds float64   `json:"seconds"`
	Port    int       `json:"port,omitempty"` // it is a server
	Says    string    `json:"says,omitempty"` // why it has no exit code of its own
	Again   bool      `json:"again"`          // it can be run again
}

// MachinePage is one machine and all that was done on it.
type MachinePage struct {
	Machine
	Began    time.Time     `json:"began"`
	Ends     time.Time     `json:"ends"` // at the latest
	HoldFor  int           `json:"hold_for,omitempty"`
	Why      string        `json:"why,omitempty"`   // it has ended
	Place    *Place        `json:"place,omitempty"` // it waits in line for its machine
	All      []Command     `json:"all"`             // the newest first
	Kept     []Kept        `json:"kept"`
	Pictures []MachineShot `json:"pictures"`
}

// Printed is what a command printed.
type Printed struct {
	Text string `json:"text"`
	Lost bool   `json:"lost"` // there was more before it
}

const (
	commandsShown = 50
	saidShown     = 256 << 10
	machineLasts  = 350 * time.Minute
)

var (
	aBranch = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._/@+-]{0,200}$`)
	aPrint  = regexp.MustCompile(`^[0-9a-f]{64}$`) // a secret's fingerprint
	aRepo   = regexp.MustCompile(`^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$`)
	escapes = regexp.MustCompile("\x1b\\[[0-9;?]*[ -/]*[@-~]|\x1b\\][^\x07\x1b]*(\x07|\x1b\\\\)|\r+\n")
)

// on puts onto a machine GitHub tells of what its line knows. It holds the lock.
func (l *line) on(m *Machine, now time.Time) {
	m.Branch, m.Page = l.branch, true
	if l.stands.State == "asked" {
		return
	}
	m.State, m.What, m.Since = l.does()
	if m.State == "waking" && l.rests.After(now.Add(time.Minute)) {
		until := l.rests
		m.Rests = &until
	}
	for _, x := range l.all {
		switch {
		case x.came != nil || x.Do != "run":
		case x.Serve > 0:
			m.Ports = append(m.Ports, x.Serve)
		case !x.passes():
			m.Commands++
		}
	}
	if m.State == "idle" && l.held(now) {
		until := l.last.Add(l.hold)
		m.Held = &until
	}
}

// url is its run at GitHub. One of another service has none.
func (l *line) url() string {
	if l.away != "" || l.mine || l.stands.State == "queued" || l.wants != nil && l.run == l.wants.Run {
		return ""
	}
	return "https://github.com/" + l.repo + "/actions/runs/" + l.run
}

// after is one that has ended, as the list has it.
func (l *line) after() Machine {
	id, _ := strconv.ParseInt(l.run, 10, 64)
	m := Machine{machineRun: machineRun{Repo: l.repo, Run: id, System: l.system, Created: l.began}, URL: l.url(), On: l.away, Mac: l.mine}
	_, m.What, _ = l.does()
	until := l.ended.Add(leftFor)
	m.State, m.Branch, m.Page, m.Since, m.Until = "ended", l.branch, true, l.ended, &until
	return m
}

// theLine is the line of a run. It holds the lock.
func (ls *Lines) theLine(repo, run string) *line {
	for id, l := range ls.all {
		if l.repo == repo && (l.run == run || l.wants != nil && l.wants.Run == run && run != "") {
			return ls.get(id)
		}
	}
	return nil
}

func (s *Server) machine(_ http.ResponseWriter, r *http.Request) (MachinePage, error) {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	l := s.lines.theLine(repoOf(r), r.PathValue("run"))
	if l == nil {
		return MachinePage{}, errNotThere
	}
	return s.pageOf(l), nil
}

func (s *Server) pageOf(l *line) MachinePage {
	now := time.Now().UTC()
	out := MachinePage{Machine: l.after(), Began: l.began, Ends: l.began.Add(machineLasts), HoldFor: int(l.hold.Seconds()), All: []Command{}, Kept: append([]Kept{}, l.kept...), Pictures: append([]MachineShot{}, l.pictures...)}
	if l.ended.IsZero() {
		out.State, out.Since, out.Until = "waits", l.began, nil
		if l.queued() {
			out.Place, out.Ends = s.placeOf(l), time.Time{}
		}
		if l.mine {
			out.Ends = time.Time{}
		}
		if l.away != "" {
			out.Ends = time.Time{} // it sleeps between two jobs, for days
		}
		l.on(&out.Machine, now)
		s.watch.state.mu.RLock()
		if m := s.watch.state.Machines[l.repo+"/"+l.run]; m.Stopping {
			out.State = "stopping"
		}
		s.watch.state.mu.RUnlock()
	} else {
		out.Why = cmp.Or(l.stands.Says, l.stands.Why)
	}
	for i := range out.Pictures {
		out.Pictures[i].Src = fmt.Sprintf("/api/v1/machines/%s/%s/pictures/%d", l.repo, l.run, i)
	}
	for _, x := range slices.Backward(l.all) {
		if (x.Do == "run" && !x.passes() || x.ofMac()) && len(out.All) < commandsShown {
			out.All = append(out.All, x.shown(l))
		}
	}
	return out
}

func (x *work) shown(l *line) Command {
	c := Command{Number: x.N, Run: x.said(), State: "runs", Began: x.left, Port: x.Serve, Again: l.ended.IsZero() && (x.Run != "" || x.ofMac())}
	switch {
	case x.came == nil && (l.stands.State != "ready" || !x.taken):
		c.State = "waits"
	case x.came == nil:
	case x.stopped || x.came.Code < 0:
		c.State, c.Says = "stopped", x.came.Says
	case x.came.Code == 0:
		c.State = "passed"
	default:
		c.State, c.Code, c.Says = "failed", x.came.Code, x.came.Says
	}
	if x.came != nil {
		c.Seconds = cmp.Or(x.came.Seconds, x.ended.Sub(x.left).Seconds())
	}
	return c
}

// theWork is a command of a machine, by the address of either. It holds the lock.
func (s *Server) theWork(r *http.Request) (*line, *work, error) {
	l := s.lines.theLine(repoOf(r), r.PathValue("run"))
	n, err := strconv.Atoi(r.PathValue("number"))
	if l == nil || err != nil || n < 1 || n > len(l.all) || l.all[n-1].Do != "run" && !l.all[n-1].ofMac() {
		return nil, nil, errNotThere
	}
	return l, l.all[n-1], nil
}

func (s *Server) commandOutput(_ http.ResponseWriter, r *http.Request) (Printed, error) {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	_, x, err := s.theWork(r)
	if err != nil {
		return Printed{}, err
	}
	out, part := Printed{Lost: x.from > 0}, x.output
	if more := len(part) - saidShown; more > 0 {
		part, out.Lost = part[more:], true
		if at := slices.Index(part, '\n'); at >= 0 {
			part = part[at+1:]
		}
	}
	// What a terminal would do with it: no colours, and of a line that was written over its last form.
	lines := strings.Split(escapes.ReplaceAllStringFunc(strings.ToValidUTF8(string(part), "�"), func(m string) string {
		if strings.HasSuffix(m, "\n") {
			return "\n"
		}
		return ""
	}), "\n")
	for i, l := range lines {
		l = strings.TrimRight(l, "\r")
		lines[i] = l[strings.LastIndex(l, "\r")+1:]
	}
	out.Text = strings.Join(lines, "\n")
	return out, nil
}

func (s *Server) commandDo(_ http.ResponseWriter, r *http.Request) (MachinePage, error) {
	action := r.PathValue("action")
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	l, x, err := s.theWork(r)
	switch {
	case err != nil:
		return MachinePage{}, err
	case !l.ended.IsZero():
		return MachinePage{}, say{status: 409, text: "The machine has ended."}
	case action == "stop" && x.came != nil:
		return MachinePage{}, say{status: 409, text: "It has ended already."}
	case action == "stop":
		if !l.unasks(x.N) {
			x.stopped = true
			l.adds(Work{Do: "stop", Of: x.N})
		}
	case action == "again" && (x.Run != "" || x.ofMac()):
		again := x.Work
		again.ID, again.Stays, again.Front = "", x.ofMac(), time.Time{}
		l.adds(again)
	default:
		return MachinePage{}, errNotThere
	}
	s.lines.write(l)
	if l.mine {
		s.mac.mu.Lock()
		s.mac.rings()
		s.mac.mu.Unlock()
		s.hub.tell("mac")
	}
	s.done(r, action+" a command", fmt.Sprintf("%s run %s: %s", l.repo, l.run, firstLine(cmp.Or(x.Name, x.Run))), nil)
	s.lineShows(l)
	return s.pageOf(l), nil
}

// onBranch is a command on a machine the page asked for, as the machine is given it: on the newest commit of its branch.
// The files are moved only while no other command runs on them; those that begin beside each other move them once,
// whichever comes first. A private repository's machine has no right to fetch, so there it is the newest commit from when
// the machine started, and the command's output says so. It holds the lock.
func (l *line) onBranch(x *work) string {
	alone := !slices.ContainsFunc(l.all, func(o *work) bool { return o != x && o.taken && o.came == nil && o.Do == "run" && !o.passes() })
	if alone || l.moved == 0 {
		l.moved = x.N
	}
	return fmt.Sprintf(`at="$(git rev-parse --absolute-git-dir)/standards-page"
until mkdir "$at.lock" 2>/dev/null; do sleep 0.2; done
if [ "$(cat "$at" 2>/dev/null)" != %[1]d ]; then
git fetch -q --no-tags origin '+refs/heads/%[2]s:refs/remotes/origin/%[2]s' 2>/dev/null || echo "standards: %[2]s could not be fetched: this is how it was when the machine started" >&2
git checkout -q --force --detach 'refs/remotes/origin/%[2]s' && echo %[1]d >"$at" || { rmdir "$at.lock"; exit 1; }
fi
rmdir "$at.lock"
%[3]s`, l.moved, x.From, x.Run)
}

func (s *Server) runCommand(_ http.ResponseWriter, r *http.Request) (CommandAt, error) {
	var in CommandIn
	if err := json.NewDecoder(http.MaxBytesReader(nil, r.Body, 64<<10)).Decode(&in); err != nil {
		return CommandAt{}, say{status: 400, text: "what to run did not come whole"}
	}
	in.Command, in.Keep = strings.TrimSpace(in.Command), slices.DeleteFunc(in.Keep, func(p string) bool { return strings.TrimSpace(p) == "" })
	if !aRepo.MatchString(in.Repo) || machinesAtOnce[in.System] == 0 {
		return CommandAt{}, say{status: 400, text: "a command needs a repository and a system"}
	}
	if in.On != "" && in.On != "github" && offered(in.On) == nil {
		return CommandAt{}, say{status: 400, text: "There is no such service."}
	}
	repo, err := s.known(in.Repo)
	if err != nil {
		return CommandAt{}, err
	}
	in.Branch = cmp.Or(in.Branch, repo.Default)
	switch {
	case in.Command == "":
		return CommandAt{}, say{status: 400, text: "Say what to run."}
	case !aBranch.MatchString(in.Branch) || strings.Contains(in.Branch, ".."):
		return CommandAt{}, say{status: 400, text: "That is no name of a branch."}
	case len(in.Keep) > 20:
		return CommandAt{}, say{status: 400, text: "Twenty files or folders to keep are the most."}
	}
	x := Work{Do: "run", Run: in.Command, Name: firstLine(in.Command), Keep: in.Keep, Tell: in.Tell, Branch: in.Branch}
	if portAsked.MatchString(x.Name) {
		x.Name = "" // (it is no request of a door)
	}
	s.hiring.Lock() // two at the same moment get one machine
	defer s.hiring.Unlock()
	if at := s.runOnOne(in, x); at.Run > 0 && !in.New {
		s.done(r, "run a command", fmt.Sprintf("%s run %d: %s", in.Repo, at.Run, firstLine(in.Command)), nil)
		return at, nil
	}
	want := wanted{system: in.System, private: repo.Private, on: in.On, long: in.Long}
	on, no, err := s.places(r.Context(), want)
	if err != nil {
		return CommandAt{}, err
	}
	if hopeless(no) {
		return CommandAt{}, say{status: 409, text: "There is no machine now: " + whyNot(no) + "."}
	}
	var at CommandAt
	if len(no) > 0 || s.ahead(want) {
		s.lines.mu.Lock()
		l := s.lines.new(strings.TrimLeft(random(24), "-_")+"0", fingerprint(random(32)), in.Repo, in.System, in.Branch)
		l.own = true
		n := l.adds(x)
		s.waitsInLine(l, Wants{On: in.On, Long: in.Long, Private: repo.Private, Since: l.began.UTC()})
		run, _ := strconv.ParseInt(l.run, 10, 64)
		at = CommandAt{Repo: in.Repo, Run: run, Number: n, New: true}
		s.lines.mu.Unlock()
	} else if on == "github" {
		at, err = s.hire(r.Context(), in, x)
	} else {
		x.From = in.Branch
		l := s.goesAway(offered(on), repo, in.Branch, in.System, strings.TrimLeft(random(24), "-_")+"0", fingerprint(random(32)), true, &x)
		run, _ := strconv.ParseInt(l.run, 10, 64)
		at = CommandAt{Repo: in.Repo, Run: run, Number: 1, New: true}
	}
	s.done(r, "run a command", fmt.Sprintf("%s run %d: %s", in.Repo, at.Run, firstLine(in.Command)), err)
	if err != nil {
		return CommandAt{}, refused(err)
	}
	return at, nil
}

// runOnOne leaves it for the machine that is there, if one is.
func (s *Server) runOnOne(in CommandIn, x Work) CommandAt {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	if in.New {
		return CommandAt{}
	}
	fits := func(l *line) bool {
		return !l.mine && (in.On == "" || in.On == cmp.Or(l.away, "github")) && (!in.Long || l.away != "")
	}
	var on *line
	for _, l := range s.lines.all {
		if l.repo == in.Repo && l.system == in.System && l.branch == in.Branch && l.ended.IsZero() && fits(l) && (on == nil || l.began.After(on.began)) {
			on = l
		}
	}
	if on == nil {
		return CommandAt{}
	}
	if on.own { // (an agent's checkout is its own, and there may be work in it: there a command runs in it as it is)
		x.From = in.Branch
	}
	n := on.adds(x)
	s.lines.write(on)
	s.lineShows(on)
	id, _ := strconv.ParseInt(on.run, 10, 64)
	return CommandAt{Repo: in.Repo, Run: id, Number: n}
}

// hire asks GitHub for a machine and leaves the command for it. Nobody else has its secret: the page needs none.
func (s *Server) hire(ctx context.Context, in CommandIn, x Work) (CommandAt, error) {
	repo, err := s.known(in.Repo)
	if err != nil {
		return CommandAt{}, err
	}
	id, secret := strings.TrimLeft(random(24), "-_")+"0", fingerprint(random(32))
	run, err := s.dispatches(ctx, repo, in.System, id, secret)
	if err != nil {
		return CommandAt{}, err
	}
	x.From = in.Branch
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	l := s.lines.new(id, secret, in.Repo, in.System, in.Branch)
	l.own, l.run, l.stands = true, itoa(run), Stands{State: "asked"}
	l.wants = &Wants{On: in.On, Long: in.Long, Private: repo.Private, Since: l.began.UTC()} // (should GitHub drop it)
	n := l.adds(x)
	s.lines.write(l)
	s.expects(in.Repo, run, in.System)
	s.lineShows(l)
	return CommandAt{Repo: in.Repo, Run: run, Number: n, New: true}, nil
}

// machineGone: GitHub says that the run of a machine has ended. One that could still say so itself has.
func (s *Server) machineGone(repo, run string) {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	if l := s.lines.theLine(repo, run); l != nil && l.run == run && l.ended.IsZero() {
		if s.dropped(l) {
			return
		}
		l.over("lost", "GitHub ended it")
		s.lines.write(l)
		s.lineShows(l)
	}
}

// commandEnded tells the owner what became of a command he waits for.
func (s *Server) commandEnded(l *line, x *work) {
	n := x.notice(l)
	go s.notify.say(fmt.Sprintf("command %s %d", l.id, x.N), n)
}

func (x *work) notice(l *line) Notice {
	c := x.shown(l)
	n := Notice{Kind: "needs", What: "command", Mood: "good", Title: short(l.repo) + ": " + c.Run, Text: "It passed after " + lasted(c.Seconds) + ".", Link: "/machines/" + l.repo + "/" + l.run, URL: l.url(), Repo: l.repo, Thing: fmt.Sprintf("command %s/%s/%d", l.repo, l.run, x.N)}
	n.Run, _ = strconv.ParseInt(l.run, 10, 64)
	switch c.State {
	case "failed":
		n.Mood, n.Text = "bad", fmt.Sprintf("It failed after %s, with exit code %d.", lasted(c.Seconds), c.Code)
	case "stopped":
		n.Mood, n.Text = "caution", strings.TrimSpace("It was stopped after "+lasted(c.Seconds)+". "+c.Says)
	}
	return n
}

func lasted(seconds float64) string {
	switch m := int(seconds/60 + 0.5); {
	case seconds < 90:
		return fmt.Sprintf("%.0f s", seconds)
	case m < 90:
		return fmt.Sprintf("%d min", m)
	default:
		return fmt.Sprintf("%.1f h", seconds/3600)
	}
}

// aFile answers with a file that came from a machine: `which` finds its name, what it is, and what it is called.
func (s *Server) aFile(w http.ResponseWriter, r *http.Request, which func(l *line, n int) (name, kind, called string)) {
	if !s.signedIn(r) {
		fail(w, say{status: 401, text: "sign in first"})
		return
	}
	n, err := strconv.Atoi(r.PathValue("number"))
	s.lines.mu.Lock()
	var name, kind, called string
	if l := s.lines.theLine(repoOf(r), r.PathValue("run")); l != nil && err == nil && n >= 0 {
		name, kind, called = which(l, n)
	}
	f, err := s.lines.open(name)
	s.lines.mu.Unlock()
	if err != nil {
		fail(w, errNotThere)
		return
	}
	defer f.Close()
	h := w.Header()
	h.Set("Content-Type", kind)
	h.Set("Cache-Control", "private, no-cache")
	h.Set("Content-Security-Policy", "default-src 'none'; sandbox")
	if called != "" {
		h.Set("Content-Disposition", fmt.Sprintf("attachment; filename=%q", called))
	}
	_, _ = io.Copy(w, f)
}

// keptFile is what the command with this number left.
func (s *Server) keptFile(w http.ResponseWriter, r *http.Request) {
	s.aFile(w, r, func(l *line, n int) (string, string, string) {
		for _, x := range l.kept {
			if x.Of == n && x.Name != "" {
				return x.Name, "application/gzip", short(l.repo) + "-" + itoa(int64(n)) + ".tar.gz"
			}
		}
		return "", "", ""
	})
}

func (s *Server) keptPicture(w http.ResponseWriter, r *http.Request) {
	s.aFile(w, r, func(l *line, n int) (string, string, string) {
		if n >= len(l.pictures) {
			return "", "", ""
		}
		return l.pictures[n].Name, shots[strings.ToLower(path.Ext(l.pictures[n].Name))], ""
	})
}
