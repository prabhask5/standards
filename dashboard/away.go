package main

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"slices"
	"strconv"
	"strings"
	"time"
)

// Machines of the connected services (sources.go). To whoever uses one it is a machine like GitHub's, and it speaks
// over the same line (line.go). What is different is who looks after it: GitHub starts and ends its own, and one of
// these is started, put to sleep and woken by this program. It sleeps whenever it has nothing to do, so the month's
// hours go into work alone, and it can stay for days with all that was built on it.

const (
	dozeAfter    = 2 * time.Minute // without work
	sleepsAtMost = 3 * 24 * time.Hour
	awayStarts   = 10 * time.Minute
	awaySilent   = 20 * time.Minute // while it is made ready, which says each of its steps
	awayLooks    = time.Minute
	awayAgain    = time.Minute // after something was not done
	awayLater    = 10 * time.Minute
	wakesTried   = 5              // then it is tried less often
	wakesAtMost  = 12 * time.Hour // a service may be down for hours, and there are days of work on it
	largestCode  = 90 << 20
)

// awayEvery is how often all of them are looked after.
var awayEvery = 3 * time.Second

// wanted is a machine somebody asks for.
type wanted struct {
	system, on    string
	private, long bool
}

// notNow is why one of those that have machines gives none.
type notNow struct {
	title, why string
	never      bool   // waiting changes nothing about it
	now        string // how it stands there, for whoever waits
}

// where says on what a new machine comes, or why there is none now. GitHub's goes first: it has no end of hours.
func (s *Server) where(ctx context.Context, x wanted) (on, why string, err error) {
	on, no, err := s.places(ctx, x)
	return on, whyNot(no), err
}

func whyNot(no []notNow) (why string) {
	for i, n := range no {
		switch {
		case i > 0 && n.title == "":
			why += ", "
		case i > 0:
			why += "; "
		}
		if n.title != "" && n.title != "GitHub" {
			why += n.title + ": "
		}
		why += n.why
	}
	return why
}

// hopeless says whether no waiting helps.
func hopeless(no []notNow) bool {
	return len(no) > 0 && !slices.ContainsFunc(no, func(n notNow) bool { return !n.never })
}

func (s *Server) places(ctx context.Context, x wanted) (on string, no []notNow, err error) {
	if x.on == "" || x.on == "github" {
		switch {
		case x.long && x.on == "" && x.system != "linux":
			return "", []notNow{{"GitHub", "a Mac comes from GitHub alone, and ends after 5 hours 50", true, ""}}, nil
		case x.long && x.on == "":
			no = append(no, notNow{"GitHub", "GitHub's machines end after 5 hours 50", true, ""})
		default:
			full, err := s.full(ctx, x.system, x.private, false)
			if full.why != "" {
				no = append(no, full)
			}
			if err != nil || full.why == "" || x.on != "" {
				return "github", no, err
			}
		}
	}
	other := false
	for i := range offers {
		o := &offers[i]
		if x.on != "" && x.on != o.name {
			continue
		}
		closed := s.closedTo(o, x)
		if closed.why == "" {
			return o.name, nil, nil
		}
		if x.on != "" {
			return o.name, []notNow{closed}, nil
		}
		if s.sources.account(o.name) != nil && x.system == "linux" { // (nobody has to hear of what the owner does not use)
			no, other = append(no, closed), true
		}
	}
	if x.on != "" {
		return "", []notNow{{"", "there is no service " + strconv.Quote(x.on), true, ""}}, nil
	}
	if x.long && !other {
		no = append(no, notNow{"", "and no other service is connected (Settings, Free machines)", true, ""})
	}
	return "", no, nil
}

func (s *Server) closedTo(o *offer, x wanted) notNow {
	a := s.sources.account(o.name)
	if x.system != "linux" {
		return notNow{o.title, "it has Linux only", true, ""}
	}
	if why := a.closed(o); why != "" {
		return notNow{o.title, why, !s.sources.tries(o.name), ""} // (one that is tried now may be there in a minute)
	}
	if x.private && !a.Private {
		return notNow{o.title, "private repositories do not go there (Settings, Free machines)", true, ""}
	}
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	if s.lines.fullAway(o, s.sources.tries(o.name)) {
		return notNow{o.title, "as many as there may be at once are there", false, s.lines.hasIt(o)}
	}
	return notNow{title: o.title}
}

// hasIt says who has the machines of a service. It holds the lock.
func (ls *Lines) hasIt(o *offer) string {
	who := []string{}
	for _, l := range ls.of(o.name) {
		if l.ended.IsZero() && (!l.asleep || l.works()) && !slices.Contains(who, l.repo) {
			who = append(who, l.repo)
		}
	}
	if len(who) == 0 {
		return ""
	}
	slices.Sort(who)
	return "in use by " + strings.Join(who, " and ")
}

// goesAway has a service make a machine. Its line is there at once, so whoever asked can leave work already.
func (s *Server) goesAway(o *offer, repo Repo, branch, system, id, secret string, own bool, x *Work) *line {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	l := s.lines.new(id, secret, repo.Name, system, branch)
	l.own = own
	if x != nil {
		l.adds(*x)
	}
	s.madeBy(o, l, repo)
	return l
}

// new is a line nobody is at yet. It holds the lock.
func (ls *Lines) new(id, secret, repo, system, branch string) *line {
	now := time.Now()
	run := now.UnixMilli() // (a number as a run of GitHub's has, and larger than any of those)
	for ls.theLine(repo, itoa(run)) != nil {
		run++
	}
	l := &line{id: id, told: ls.say, secret: secret, repo: repo, system: system, branch: branch, run: itoa(run), files: map[string]string{}, last: now, began: now, changed: make(chan struct{})}
	ls.all[id] = l
	return l
}

// madeBy has a service make the machine of a line. It holds the lock.
func (s *Server) madeBy(o *offer, l *line, repo Repo) {
	key, now := random(32), time.Now()
	l.key, l.attempt, l.away, l.last, l.began = fingerprint(key), 1, o.name, now, now
	l.stands = Stands{State: "preparing", Doing: o.title + " starts it"}
	l.tell()
	s.lines.write(l)
	s.lineShows(l)
	go s.bringsUp(o, l, key, repo, cmp.Or(l.branch, repo.Default))
}

// bringsUp makes it and has it begin. Whatever goes wrong is said to whoever waits, and nothing is left behind.
func (s *Server) bringsUp(o *offer, l *line, key string, repo Repo, branch string) {
	ctx, stop := context.WithTimeout(context.Background(), awayStarts)
	defer stop()
	err := func() error {
		svc := s.sources.service(o.name)
		if svc == nil {
			return errors.New(o.title + " is not connected")
		}
		if h, err := svc.free(ctx); err != nil { // (it may have become another plan since)
			return err
		} else {
			s.sources.counted(o.name, h)
		}
		if repo.Private {
			if err := s.brings(ctx, l, branch, repo.Default); err != nil {
				return err
			}
		}
		if err := s.roomFor(ctx, o, svc, false); err != nil {
			return err
		}
		a, most := s.sources.account(o.name), 24*time.Hour
		if a == nil {
			return errors.New("it is not connected any more")
		}
		if h := a.hours(o); h != nil {
			most = time.Duration((h.Of - h.Used) * float64(time.Hour))
		}
		vm, err := svc.start(ctx, s.namedAs()+l.called(), max(most, time.Hour))
		s.lines.mu.Lock()
		s.lines.get(l.id) // (another version of this program may have heard of its end meanwhile, here and below)
		over := !l.ended.IsZero() || err != nil
		if !over {
			l.vm, l.counted, l.looked = vm, time.Now(), time.Now()
			s.lines.write(l)
		}
		s.lines.mu.Unlock()
		if over { // (with the key it was made with: there may be another by now, or none)
			if vm != "" {
				ctx, stop := context.WithTimeout(context.Background(), awayStarts)
				defer stop()
				if err := svc.remove(ctx, vm); err != nil {
					slog.Warn("a machine was not removed", "service", o.name, "error", err)
				}
			}
			return err
		}
		_, err = svc.tell(ctx, vm, s.begins(l, key, repo, branch))
		return err
	}()
	if err == nil {
		return
	}
	slog.Warn("a machine did not come up", "service", o.name, "error", err)
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	s.lines.get(l.id)
	if l.ended.IsZero() {
		l.over("failed", o.title+": "+err.Error())
	}
	s.lines.write(l)
	s.lineShows(l)
}

// brings has a private repository's files lie here for its machine, which has no right to fetch them itself.
func (s *Server) brings(ctx context.Context, l *line, branch, fallback string) error {
	code, err := s.gh.Raw(ctx, "repos/"+l.repo+"/tarball/"+branch, largestCode)
	if missing(err) && !l.own { // (a branch only the agent has: its checkout comes afterwards, and this is what it builds on)
		code, err = s.gh.Raw(ctx, "repos/"+l.repo+"/tarball/"+fallback, largestCode)
	}
	if err != nil {
		return fmt.Errorf("%s of %s could not be read: %w", branch, l.repo, err)
	}
	f, err := os.CreateTemp(s.lines.dir, l.id+"-file-")
	if err != nil {
		return err
	}
	_, err = f.Write(code)
	if err = errors.Join(err, f.Close()); err != nil {
		_ = os.Remove(f.Name())
		return err
	}
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	s.lines.get(l.id)
	l.files["in"] = f.Name()
	s.lines.write(l)
	return nil
}

// begins is what the new machine is told: to fetch the repository and standards, and to go on as one of GitHub's does.
// Its key comes with the script and in no command.
func (s *Server) begins(l *line, key string, repo Repo, branch string) string {
	vars := []string{}
	for _, x := range [][2]string{{"MACHINE_ADDRESS", s.address + "/hooks/machines/" + l.id}, {"MACHINE_KEY", key}, {"MACHINE_SYSTEM", l.system}, {"MACHINE_REPOSITORY", repo.Name}, {"MACHINE_BRANCH", branch},
		{"MACHINE_PRIVATE", strconv.FormatBool(repo.Private)}, {"MACHINE_STANDARDS", s.watch.whose()}, {"MACHINE_AWAY", "1"}} {
		vars = append(vars, "export "+x[0]+"="+quoted(x[1]))
	}
	return strings.Join(vars, "\n") + "\n" + begin
}

const begin = `set -eu
d="$HOME/standards"
rm -rf "$d"
mkdir -p "$d/temp"
cd "$d"
(umask 077; printf 'Authorization: Bearer %s\n' "$MACHINE_KEY" >key)
cat >begin.sh <<'END'
again() { for n in 1 2 3 4; do "$@" && return 0; sleep $((n * 5)); done; return 1; }
say() { curl -fsS -m 20 --retry 5 --retry-all-errors -A standards-machine -H @key -H 'Content-Type: application/json' -d "$1" "$MACHINE_ADDRESS/state" >/dev/null || true; }
fails() { say "{\"state\": \"ended\", \"why\": \"failed\", \"says\": \"$1\"}"; exit 1; }
say '{"state": "preparing", "doing": "the repository"}'
again git clone -q --depth 1 --branch v2 "https://github.com/$MACHINE_STANDARDS" kit || fails "standards could not be fetched from GitHub"
if [ "$MACHINE_PRIVATE" = true ]; then
  mkdir work
  curl -fsS --retry 5 --retry-all-errors -A standards-machine -H @key -o code.tar.gz "$MACHINE_ADDRESS/files" && tar -xzf code.tar.gz -C work --strip-components=1 || fails "the repository's files did not come"
  rm code.tar.gz
  git -C work init -q -b "$MACHINE_BRANCH" && git -C work add -A -f && git -C work -c user.name=standards -c user.email=standards@example.com commit -q --allow-empty --no-verify -m "The files of $MACHINE_BRANCH" || fails "the repository's files could not be put in place"
  git -C work update-ref "refs/remotes/origin/$MACHINE_BRANCH" HEAD
else
  again git clone -q "https://github.com/$MACHINE_REPOSITORY" work || fails "the repository could not be fetched from GitHub"
fi
export RUNNER_TEMP="$PWD/temp"
python3 kit/ci/standards.py --root work on-machine away || fails "what works there did not begin. Right after a new version of the dashboard that is so until standards' tag has moved: try it again in some minutes"
END
setsid nohup bash begin.sh >begin.log 2>&1 </dev/null &
`

// ---- Looking after them ---------------------------------------------------------------------------

func (s *Server) tendAway(ctx context.Context) {
	posts := time.Time{}
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(awayEvery):
			s.tendsAway(time.Now())
			go s.sweeps(ctx, time.Now())
			if time.Since(posts) > time.Hour {
				posts = time.Now()
				go s.tidyPost(ctx, posts)
			}
		}
	}
}

// tendsAway has each be as it should: gone, asleep or awake. What a service has to do for that is done beside this.
func (s *Server) tendsAway(now time.Time) {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	for id, l := range s.lines.all {
		if l.away == "" || l.acts || !l.ended.IsZero() && l.vm == "" {
			continue
		}
		l = s.lines.get(id) // (the version of this program before this one may have done something to it since)
		o := offered(l.away)
		if o == nil {
			continue
		}
		if l.ended.IsZero() {
			switch {
			case l.stands.State != "ready" && (l.vm == "" && now.Sub(l.began) > awayStarts+time.Minute || now.Sub(l.last) > awaySilent):
				l.over("failed", o.title+"'s machine did not come up")
			case l.asleep && !l.works() && now.Sub(l.last) > sleepsAtMost:
				l.over("idle", "nobody used it for three days")
			}
			if !l.ended.IsZero() {
				s.lines.write(l)
				s.lineShows(l)
			}
		}
		if l.vm != "" && !l.asleep && now.Sub(l.counted) > awayLooks {
			s.counts(l, now)
		}
		if l.vm == "" || now.Before(l.rests) {
			continue
		}
		busy := l.works() || now.Sub(l.last) < dozeAfter
		switch {
		case !l.ended.IsZero():
			s.acts(l, func(ctx context.Context, svc service, vm string) error { return svc.remove(ctx, vm) }, s.removed)
		case l.stands.State != "ready":
		case l.asleep && l.works():
			s.acts(l, func(ctx context.Context, svc service, vm string) error {
				if _, err := svc.free(ctx); err != nil { // (it slept for days, and the plan may be another)
					return err
				}
				return svc.wake(ctx, vm)
			}, s.woken)
		case l.asleep && !l.slept: // the version of this program before this one may have ended before it was so
			s.dozes(l)
		case !l.asleep && !busy:
			s.counts(l, now)
			l.asleep, l.slept = true, false // from now on it is given nothing: it might not read it any more
			l.tell()
			s.lines.write(l)
			s.lineShows(l)
			s.dozes(l)
		case !l.asleep && now.Sub(l.looked) > awayLooks:
			l.looked = now
			works, on := l.works(), false
			s.acts(l, func(ctx context.Context, svc service, vm string) (err error) {
				on, err = svc.awake(ctx, vm, works)
				return err
			}, func(l *line, err error) { s.looked(l, on, err) })
		}
	}
}

// acts does one thing to a machine at a time, without the lock, and says then how it went. It holds the lock.
func (s *Server) acts(l *line, do func(ctx context.Context, svc service, vm string) error, went func(l *line, err error)) {
	l.acts = true
	name, vm := l.away, l.vm
	go func() {
		ctx, stop := context.WithTimeout(context.Background(), awayStarts)
		defer stop()
		svc, err := s.sources.service(name), errNoService
		if svc != nil {
			err = do(ctx, svc, vm)
		}
		s.lines.mu.Lock()
		defer s.lines.mu.Unlock()
		s.lines.get(l.id)
		l.acts = false
		went(l, err)
		s.lines.write(l)
		s.lineShows(l)
	}()
}

// dozes puts one to sleep that is to be, unless it is: an answer may have been lost, or this program replaced.
func (s *Server) dozes(l *line) {
	on := false
	s.acts(l, func(ctx context.Context, svc service, vm string) (err error) {
		if on, err = svc.awake(ctx, vm, false); on {
			err = svc.sleep(ctx, vm)
		}
		return err
	}, func(l *line, err error) {
		if on {
			s.counts(l, time.Now())
		}
		s.slept(l, err)
	})
}

func (s *Server) counts(l *line, now time.Time) {
	if h := now.Sub(l.counted); !l.counted.IsZero() && offered(l.away).hours > 0 {
		s.sources.ran(l.away, h)
	}
	l.counted, l.unsaved = now, true
}

// errNoService: its key is put away. What is there is removed with that (sweeps).
var errNoService = errors.New("the service is not connected")

func (s *Server) removed(l *line, err error) {
	if err != nil && !errors.Is(err, errNoService) {
		slog.Warn("a machine was not removed", "service", l.away, "error", err)
		l.rests = time.Now().Add(awayAgain)
		return
	}
	l.vm = ""
}

func (s *Server) slept(l *line, err error) {
	if err == nil || l.gone(err) {
		l.slept = true
		return
	}
	slog.Warn("a machine does not go to sleep", "service", l.away, "error", err)
	l.asleep, l.rests = false, time.Now().Add(awayAgain) // (it is counted on from when it was to sleep)
	l.tell()
}

func (s *Server) woken(l *line, err error) {
	now := time.Now()
	if err == nil {
		l.asleep, l.failed, l.fails, l.rests, l.counted, l.looked = false, 0, time.Time{}, time.Time{}, now, now
		l.tell()
		return
	}
	if l.gone(err) {
		return
	}
	slog.Warn("a machine does not wake up", "service", l.away, "error", err)
	if wait := waits(err); wait > 0 { // it says when
		l.rests = now.Add(wait)
		return
	}
	if l.failed++; l.failed == 1 {
		l.fails = now
	}
	if l.rests = now.Add(awayAgain); l.failed >= wakesTried {
		l.rests = now.Add(awayLater)
	}
	if now.Sub(l.fails) > wakesAtMost && l.ended.IsZero() {
		l.over("lost", offered(l.away).title+" does not wake it up: "+err.Error())
	}
}

// looked: a service may put a machine to sleep by itself, also while it works. Then it is woken, as soon as it may be.
func (s *Server) looked(l *line, on bool, err error) {
	switch {
	case err != nil && !l.gone(err):
		slog.Warn("a machine could not be looked at", "service", l.away, "error", err)
	case err == nil && !on && l.ended.IsZero():
		s.counts(l, time.Now())
		l.asleep, l.slept = true, true
		l.tell()
	}
}

// gone: the service knows nothing of it any more.
func (l *line) gone(err error) bool {
	if !noSuch(err) {
		return false
	}
	l.vm = ""
	if l.ended.IsZero() {
		l.over("lost", offered(l.away).title+" does not have it any more")
	}
	return true
}

// there is one that is there, as the list has it. It holds the lock.
func (l *line) there(now time.Time) Machine {
	m := l.after()
	m.Until = nil
	l.on(&m, now)
	return m
}

// stopAway ends one of a service, where it is one.
func (s *Server) stopAway(r *http.Request, repo, run string) bool {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	l := s.lines.theLine(repo, run)
	if l == nil || l.away == "" && !l.mine {
		return false
	}
	if l.ended.IsZero() {
		l.over("stopped", "the owner ended it on the dashboard")
		s.lines.write(l)
		s.lineShows(l)
	}
	at := "the owner's Mac"
	if !l.mine {
		at = offered(l.away).title
	}
	s.done(r, "stop a machine", repo+" at "+at, nil)
	return true
}

// asksFor is what an agent says that wants a machine this program asks for.
type asksFor struct {
	Repository, Session, System, Branch, On string
	Long                                    bool
}

// may says whether whoever asks may have a machine for a repository. It shows that it may write there by a name it
// left, with nothing behind it, which says the machine and the secret's fingerprint; GitHub lets nobody else do that.
// Where the machine is there already (the answer before this one was lost), it is given. What is no is answered here.
func (s *Server) may(w http.ResponseWriter, r *http.Request, id string, said *asksFor) (repo Repo, had *line, ok bool) {
	said.Session = strings.ToLower(said.Session)
	repo, err := s.known(said.Repository)
	switch {
	case !lineID.MatchString(id) || !aPrint.MatchString(said.Session) || said.Branch != "" && (!aBranch.MatchString(said.Branch) || strings.Contains(said.Branch, "..")):
		plain(w, 400, "its session is no fingerprint of a secret")
		return
	case err != nil:
		plain(w, 403, "not a repository that is watched")
		return
	}
	// Whoever is nobody makes GitHub answer one question at a time, and keeps no one from starting a machine meanwhile.
	if !s.proving.TryLock() {
		plain(w, 503, "somebody else asks just now")
		return
	}
	defer s.proving.Unlock()
	s.lines.mu.Lock()
	had = s.lines.get(id)
	s.lines.mu.Unlock()
	if had != nil {
		if had.secret != said.Session || had.away == "" && had.wants == nil && !had.mine {
			plain(w, 409, "this machine is there already")
			return
		}
		return repo, had, true
	}
	return repo, nil, s.shown(w, r, repo.Name, id, said.Session)
}

// shown is whether a name in the repository says that whoever asks may write there. What is no is answered here.
func (s *Server) shown(w http.ResponseWriter, r *http.Request, repo, id, session string) bool {
	var err error
	var ref struct{ Ref string }
	name := ""
looks:
	for n := range 3 { // (it was pushed this moment, and GitHub may need another to say so)
		if n > 0 {
			time.Sleep(time.Second)
		}
		for _, name = range shownAs(id, session) {
			if err = s.gh.Get(r.Context(), "repos/"+repo+"/git/ref/"+name, &ref); !missing(err) {
				break looks
			}
		}
	}
	if err != nil || ref.Ref != "refs/"+name {
		var g *Refusal
		if err != nil && !errors.As(err, &g) {
			plain(w, 503, "GitHub cannot be asked now")
			return false
		}
		plain(w, 403, "whoever asks has not shown that they may write to the repository")
		return false
	}
	return true
}

// lineAway: an agent wants a machine of a service.
func (s *Server) lineAway(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	var said asksFor
	if !lettered(w, r, &said) {
		return
	}
	repo, had, ok := s.may(w, r, id, &said)
	switch {
	case !ok:
		return
	case had != nil:
		sent(w, map[string]string{"on": had.away, "title": had.title()})
		return
	}
	again := false // whoever asks is to ask once more, and shows the same name then
	defer func() {
		if !again {
			go s.unnames(repo.Name, id, said.Session)
		}
	}()
	s.hiring.Lock()
	defer s.hiring.Unlock()
	on, why, err := s.where(r.Context(), wanted{system: said.System, private: repo.Private, on: said.On, long: said.Long})
	if err == nil && why == "" && on == "github" { // there is one again meanwhile
		on, why, err = s.where(r.Context(), wanted{system: said.System, private: repo.Private, long: true})
	}
	switch {
	case err != nil:
		again = true
		plain(w, 503, "GitHub cannot be asked now")
		return
	case why != "":
		plain(w, 409, why)
		return
	}
	o := offered(on)
	s.goesAway(o, repo, said.Branch, said.System, id, said.Session, false, nil)
	sent(w, map[string]string{"on": o.name, "title": o.title})
}

// shownAs is what whoever asks for a machine pushes, to show that they may write to the repository: a name that shows
// up nowhere, or a branch, where all a session may push are branches.
func shownAs(id, session string) []string {
	return []string{"standards/machines/" + id + "-" + session, "heads/standards/run-machine-" + id + "-" + session}
}

// unnames takes a machine's name out of a repository again.
func (s *Server) unnames(repo, id, session string) {
	ctx, stop := context.WithTimeout(context.Background(), time.Minute)
	defer stop()
	left := shownAs(id, session)
	for n := range 4 {
		time.Sleep(time.Duration(n*n) * 2 * time.Second)
		left = slices.DeleteFunc(left, func(name string) bool {
			err := s.gh.Send(ctx, http.MethodDelete, "repos/"+repo+"/git/refs/"+name, nil, nil)
			return err == nil || missing(err)
		})
		if len(left) == 0 {
			return
		}
	}
	slog.Warn("a machine's name is still in the repository", "repository", repo)
}
