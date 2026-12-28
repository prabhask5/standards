package main

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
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
	wakesTried   = 5
	largestCode  = 90 << 20
)

// awayEvery is how often all of them are looked after.
var awayEvery = 3 * time.Second

// wanted is a machine somebody asks for.
type wanted struct {
	system, on    string
	private, long bool
}

// where says on what a new machine comes, or why there is none now. GitHub's goes first: it has no end of hours.
func (s *Server) where(ctx context.Context, x wanted) (on, why string, err error) {
	if x.on == "" || x.on == "github" {
		switch {
		case x.long && x.on == "":
			why = "GitHub's machines end after 5 hours 50"
		default:
			if why, err = s.full(ctx, x.system, x.private, false); err != nil || why == "" || x.on != "" {
				return "github", why, err
			}
		}
	}
	other := false
	for i := range offers {
		o := &offers[i]
		if x.on != "" && x.on != o.name {
			continue
		}
		no := s.closedTo(o, x)
		if no == "" {
			return o.name, "", nil
		}
		if x.on != "" {
			return o.name, o.title + ": " + no, nil
		}
		if s.sources.account(o.name) != nil && x.system == "linux" { // (nobody has to hear of what the owner does not use)
			why, other = why+"; "+o.title+": "+no, true
		}
	}
	if x.long && !other {
		why += ", and no other service is connected (Settings, Free machines)"
	}
	if x.on != "" {
		return "", "there is no service " + strconv.Quote(x.on), nil
	}
	return "", why, nil
}

func (s *Server) closedTo(o *offer, x wanted) string {
	a := s.sources.account(o.name)
	if x.system != "linux" {
		return "it has Linux only"
	}
	if why := a.closed(o); why != "" {
		return why
	}
	if x.private && !a.Private {
		return "private repositories do not go there (Settings, Free machines)"
	}
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	if s.lines.fullAway(o) {
		return "as many as there may be at once are there"
	}
	return ""
}

// goesAway has a service make a machine. Its line is there at once, so whoever asked can leave work already.
func (s *Server) goesAway(o *offer, repo Repo, branch, system, id, secret string, own bool, x *Work) *line {
	now, key := time.Now(), random(32)
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	run := now.UnixMilli() // (a number as a run of GitHub's has, and larger than any of those)
	for s.lines.theLine(repo.Name, itoa(run)) != nil {
		run++
	}
	l := &line{id: id, own: own, told: s.lines.say, secret: secret, key: fingerprint(key), repo: repo.Name, system: system, branch: branch, run: itoa(run), attempt: 1, away: o.name,
		stands: Stands{State: "preparing", Doing: o.title + " starts it"}, files: map[string]string{}, last: now, began: now, changed: make(chan struct{})}
	if x != nil {
		l.adds(*x)
	}
	s.lines.all[id] = l
	s.lines.write(l)
	s.lineShows(l)
	go s.bringsUp(o, l, key, repo, cmp.Or(branch, repo.Default))
	return l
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
			if err := s.brings(ctx, l, branch); err != nil {
				return err
			}
		}
		s.roomFor(ctx, o, svc, false)
		most := 24 * time.Hour
		if h := s.sources.account(o.name).hours(o); h != nil {
			most = time.Duration((h.Of - h.Used) * float64(time.Hour))
		}
		vm, err := svc.start(ctx, s.namedAs()+l.called(), max(most, time.Hour))
		s.lines.mu.Lock()
		l.vm, l.counted, l.looked = vm, time.Now(), time.Now()
		over := !l.ended.IsZero()
		s.lines.write(l)
		s.lines.mu.Unlock()
		if err != nil || over { // (over: it is removed when all of them are looked after)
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
	if l.ended.IsZero() {
		l.over("failed", o.title+": "+err.Error())
	}
	s.lines.write(l)
	s.lineShows(l)
}

// brings has a private repository's files lie here for its machine, which has no right to fetch them itself.
func (s *Server) brings(ctx context.Context, l *line, branch string) error {
	code, err := s.gh.Raw(ctx, "repos/"+l.repo+"/tarball/"+branch, largestCode)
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
	l.files["in"] = f.Name()
	s.lines.write(l)
	return nil
}

// begins is what the new machine is told: to fetch the repository and standards, and to go on as one of GitHub's does.
// Its key comes with the script and not in a command, which anybody on the machine could read.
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
cat >begin.sh <<'END'
again() { for n in 1 2 3 4; do "$@" && return 0; sleep $((n * 5)); done; return 1; }
say() { curl -fsS -m 20 --retry 5 --retry-all-errors -A standards-machine -H "Authorization: Bearer $MACHINE_KEY" -H 'Content-Type: application/json' -d "$1" "$MACHINE_ADDRESS/state" >/dev/null || true; }
fails() { say "{\"state\": \"ended\", \"why\": \"failed\", \"says\": \"$1\"}"; exit 1; }
say '{"state": "preparing", "doing": "the repository"}'
again git clone -q --depth 1 --branch v2 "https://github.com/$MACHINE_STANDARDS" kit || fails "standards could not be fetched from GitHub"
if [ "$MACHINE_PRIVATE" = true ]; then
  mkdir work
  curl -fsS --retry 5 --retry-all-errors -A standards-machine -H "Authorization: Bearer $MACHINE_KEY" -o code.tar.gz "$MACHINE_ADDRESS/files" && tar -xzf code.tar.gz -C work --strip-components=1 || fails "the repository's files did not come"
  rm code.tar.gz
  git -C work init -q -b "$MACHINE_BRANCH" && git -C work add -A -f && git -C work -c user.name=standards -c user.email=standards@example.com commit -q --allow-empty --no-verify -m "The files of $MACHINE_BRANCH" || fails "the repository's files could not be put in place"
  git -C work update-ref "refs/remotes/origin/$MACHINE_BRANCH" HEAD
else
  again git clone -q "https://github.com/$MACHINE_REPOSITORY" work || fails "the repository could not be fetched from GitHub"
fi
export RUNNER_TEMP="$PWD/temp"
exec python3 kit/ci/standards.py --root work on-machine away
END
setsid nohup bash begin.sh >begin.log 2>&1 </dev/null &
`

// ---- Looking after them ---------------------------------------------------------------------------

func (s *Server) tendAway(ctx context.Context) {
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(awayEvery):
			s.tendsAway(time.Now())
		}
	}
}

// tendsAway has each be as it should: gone, asleep or awake. What a service has to do for that is done beside this.
func (s *Server) tendsAway(now time.Time) {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	for _, l := range s.lines.all {
		if l.away == "" || l.acts || !l.ended.IsZero() && l.vm == "" {
			continue
		}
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
			s.acts(l, func(ctx context.Context, svc service, vm string) error { return svc.wake(ctx, vm) }, s.woken)
		case !l.asleep && !busy:
			s.counts(l, now)
			l.asleep = true // from now on it is given nothing: it might not read it any more
			l.tell()
			s.lines.write(l)
			s.lineShows(l)
			s.acts(l, func(ctx context.Context, svc service, vm string) error { return svc.sleep(ctx, vm) }, s.slept)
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
		svc, err := s.sources.service(name), error(nil)
		if svc != nil {
			err = do(ctx, svc, vm)
		}
		s.lines.mu.Lock()
		defer s.lines.mu.Unlock()
		l.acts = false
		went(l, err)
		s.lines.write(l)
		s.lineShows(l)
	}()
}

func (s *Server) counts(l *line, now time.Time) {
	if h := now.Sub(l.counted); !l.counted.IsZero() && offered(l.away).hours > 0 {
		s.sources.ran(l.away, h)
	}
	l.counted, l.unsaved = now, true
}

func (s *Server) removed(l *line, err error) {
	if err != nil {
		slog.Warn("a machine was not removed", "service", l.away, "error", err)
		l.rests = time.Now().Add(awayAgain)
		return
	}
	l.vm = ""
}

func (s *Server) slept(l *line, err error) {
	if err == nil || l.gone(err) {
		return
	}
	slog.Warn("a machine does not go to sleep", "service", l.away, "error", err)
	l.asleep, l.rests, l.counted = false, time.Now().Add(awayAgain), time.Now()
	l.tell()
}

func (s *Server) woken(l *line, err error) {
	now := time.Now()
	if err == nil {
		l.asleep, l.failed, l.rests, l.counted, l.looked = false, 0, time.Time{}, now, now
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
	l.rests = now.Add(awayAgain)
	if l.failed++; l.failed >= wakesTried && l.ended.IsZero() {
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
		l.asleep = true
		l.tell()
	}
}

// gone: the service knows nothing of it any more.
func (l *line) gone(err error) bool {
	if !noSuch(err) {
		return false
	}
	if l.vm = ""; l.ended.IsZero() {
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
	if l == nil || l.away == "" {
		return false
	}
	if l.ended.IsZero() {
		l.over("stopped", "the owner ended it on the dashboard")
		s.lines.write(l)
		s.lineShows(l)
	}
	s.done(r, "stop a machine", fmt.Sprintf("%s at %s", repo, offered(l.away).title), nil)
	return true
}

// lineAway: an agent wants a machine of a service. It shows that it may write to the repository by a name it left
// there, with nothing behind it, which says the machine and the secret's fingerprint; GitHub lets nobody else do that.
func (s *Server) lineAway(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	var said struct {
		Repository, Session, System, Branch, On string
		Long                                    bool
	}
	if !lettered(w, r, &said) {
		return
	}
	said.Session = strings.ToLower(said.Session)
	repo, err := s.known(said.Repository)
	switch {
	case !lineID.MatchString(id) || !aPrint.MatchString(said.Session) || said.Branch != "" && !aBranch.MatchString(said.Branch):
		plain(w, 400, "its session is no fingerprint of a secret")
		return
	case err != nil:
		plain(w, 403, "not a repository that is watched")
		return
	}
	s.hiring.Lock() // (and whoever is nobody makes GitHub answer one question at a time)
	defer s.hiring.Unlock()
	s.lines.mu.Lock()
	had := s.lines.get(id)
	s.lines.mu.Unlock()
	if had != nil {
		if had.secret != said.Session { // (the same one again: its answer was lost)
			plain(w, 409, "this machine is there already")
			return
		}
		sent(w, map[string]string{"on": had.away, "title": offered(had.away).title})
		return
	}
	name := "standards/machines/" + id + "-" + said.Session
	var ref struct{ Ref string }
	for n := range 3 { // (it was pushed this moment, and GitHub may need another to say so)
		if n > 0 {
			time.Sleep(time.Second)
		}
		if err = s.gh.Get(r.Context(), "repos/"+repo.Name+"/git/ref/"+name, &ref); !missing(err) {
			break
		}
	}
	if err != nil || ref.Ref != "refs/"+name {
		var g *Refusal
		if err != nil && !errors.As(err, &g) {
			plain(w, 503, "GitHub cannot be asked now")
			return
		}
		plain(w, 403, "whoever asks has not shown that they may write to the repository")
		return
	}
	go func() {
		ctx, stop := context.WithTimeout(context.Background(), time.Minute)
		defer stop()
		if err := s.gh.Send(ctx, http.MethodDelete, "repos/"+repo.Name+"/git/refs/"+name, nil, nil); err != nil {
			slog.Warn("a machine's name is still in the repository", "repository", repo.Name, "error", err)
		}
	}()
	on, why, err := s.where(r.Context(), wanted{system: said.System, private: repo.Private, on: said.On, long: said.Long})
	if err == nil && why == "" && on == "github" { // there is one again meanwhile
		on, why, err = s.where(r.Context(), wanted{system: said.System, private: repo.Private, long: true})
	}
	switch {
	case err != nil:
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
