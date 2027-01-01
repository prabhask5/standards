package main

import (
	"bytes"
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// A change is merged once agents that did not write it have reviewed it, where the owner has that on. No model runs
// here: whoever wrote the change starts them (`standards review`), and `standards wait` leaves what they found in a
// comment of the pull request (ci/standards_ci/review.py). This reads it there and says on GitHub, in a check of the
// App's that the repositories' rule asks for (reconcile.py, step_ruleset), whether the change may be merged. The owner
// alone can merge one without: in a browser, or from an app with the passcode each time, never with a token alone or through
// an agent.

const (
	reviewCheck = "standards / review"
	reviewMark  = "<!-- standards:review -->"
	reviewSaid  = "<!-- standards:reviewed "
	reviewSmall = 10        // lines of code: a change of no more needs none
	reviewLate  = time.Hour // after CI has passed: nobody will come any more, and the owner is asked
)

// What counts as a line of code: the same words as in review.py, which a test compares.
var (
	codeFile = regexp.MustCompile(`\.(go|py|[cm]?[jt]sx?|rs|svelte|vue|swift|kts?|java|c|cc|cpp|cxx|h|hh|hpp|m|mm|cs|rb|php|css|scss|sass|less|html|sh|bash|sql|toml|ya?ml|tf|proto)$|(^|/)(Dockerfile|Makefile|CMakeLists\.txt)$`)
	madeFile = regexp.MustCompile(`(^|/)(pnpm-lock\.yaml|package-lock\.json|Cargo\.lock|go\.sum|uv\.lock)$|(^|/)(vendor|node_modules|dist)/|\.min\.(js|css)$`)
	pictured = regexp.MustCompile(`^([0-9a-f]{40})/(.+)$`)
)

// Finding is one thing the agents found, and what became of it.
type Finding struct {
	Kind     string `json:"kind,omitempty"`
	Severity string `json:"severity,omitempty"`
	State    string `json:"state" one:"open,left,fixed"`
	Text     string `json:"text"`
	How      string `json:"how,omitempty"` // what shows it: the input, the steps, the screen
	Why      string `json:"why,omitempty"` // why it was left
	File     string `json:"file,omitempty"`
	Line     int    `json:"line,omitempty"`
	Picture  string `json:"picture,omitempty"`
}

// Review is what fresh agents said of a pull request.
type Review struct {
	Is       string    `json:"is" one:"done,open,due"`
	Commit   string    `json:"commit"`  // it is said of
	Current  bool      `json:"current"` // that is still what would be merged
	Agents   int       `json:"agents"`
	Agent    string    `json:"agent"`
	Did      string    `json:"did"`
	Summary  string    `json:"summary"`
	Why      string    `json:"why,omitempty"` // why it does not count, in the command's words
	Findings []Finding `json:"findings"`
	More     int       `json:"more,omitempty"` // findings there was no room for
	At       time.Time `json:"at"`
	URL      string    `json:"url"`
}

func (r *Review) open() (n int) {
	for _, f := range r.Findings {
		if f.State == "open" {
			n++
		}
	}
	return n
}

// said is whether anybody looked: a comment also says of a small change that nobody has to, and of a new one that nobody did.
func (r *Review) said() bool {
	return (r.Is == "done" || r.Is == "open" || r.Is == "due") && (r.Summary != "" || len(r.Findings) > 0)
}

// writes is whether a comment is of somebody who may write to the repository. In a public one anybody can leave what looks
// like a review.
func writes(association string) bool {
	return association == "OWNER" || association == "MEMBER" || association == "COLLABORATOR"
}

// reviewIn reads a comment. Nothing for any other, and for one from before the dashboard read them.
func reviewIn(body, association string) *Review {
	rest, is := strings.CutPrefix(strings.ReplaceAll(body, "\r\n", "\n"), reviewMark+"\n"+reviewSaid)
	line, _, _ := strings.Cut(rest, "\n")
	line, ends := strings.CutSuffix(strings.TrimRight(line, " "), " -->")
	if !is || !ends || !writes(association) {
		return nil
	}
	var said struct {
		Head string `json:"head"`
		Read string `json:"read"`
		Review
	}
	if json.Unmarshal([]byte(line), &said) != nil || !sha.MatchString(said.Head) {
		return nil
	}
	r := said.Review
	r.Commit, r.Agent, r.Findings = said.Head, cmp.Or(r.Agent, "a fresh agent"), append([]Finding{}, r.Findings...)
	if r.Is == "due" && sha.MatchString(said.Read) {
		r.Commit = said.Read // it is of what was read, and no longer holds for what came since
	}
	for i := range r.Findings {
		if f := &r.Findings[i]; f.State != "left" && f.State != "fixed" {
			f.State = "open"
		}
	}
	if r.Is == "done" && r.open() > 0 {
		r.Is = "open"
	}
	return &r
}

// reviewed is the review of a pull request, among its comments.
func (w *Watcher) reviewed(ctx context.Context, repo string, number int) (*Review, error) {
	all, err := Pages[struct {
		Body string    `json:"body"`
		By   string    `json:"author_association"`
		At   time.Time `json:"updated_at"`
		URL  string    `json:"html_url"`
	}](ctx, w.gh, "repos/"+repo+"/issues/"+itoa(int64(number))+"/comments", "", 1000)
	if err != nil {
		return nil, err
	}
	var last *Review
	for _, c := range all {
		if r := reviewIn(c.Body, c.By); r != nil {
			r.At, r.URL = c.At, c.URL
			last = r
		}
	}
	return last, nil
}

func (w *Watcher) wantsReview() bool {
	v, err := w.store.Settings()
	return err == nil && v.Review
}

// weigh says how a pull request's review stands: `reviewed`, `due`, `open` where a finding is, and `none` where nobody
// asks for one.
func (w *Watcher) weigh(ctx context.Context, p *Pull, r *Review) (word string, findings int, err error) {
	wanted := w.wantsReview()
	if r != nil && (r.Is == "done" || wanted) {
		covers, err := w.covers(ctx, p.Repo, r.Commit, p.Commit)
		switch {
		case err != nil:
			return "", 0, err
		case covers && r.Is == "done":
			return "reviewed", 0, nil
		case covers && r.Is == "open":
			return "open", max(1, r.open()), nil
		}
	}
	if !wanted || p.State != "open" {
		return "none", 0, nil
	}
	if needless, err := w.needless(ctx, p); err != nil || needless {
		return "none", 0, err
	}
	return "due", 0, nil
}

// covers is whether what was said of one commit holds for another: it is the same, or GitHub made it since by taking in
// what is new on the base ("Update branch"), which was reviewed where it was written.
func (w *Watcher) covers(ctx context.Context, repo, said, head string) (bool, error) {
	key := "covers " + repo + " " + said + " " + head
	if v, known := w.weighed.Load(key); known {
		return v.(bool), nil
	}
	at := head
	for n := 0; at != said; n++ {
		var c struct {
			Committer person `json:"committer"`
			Commit    struct {
				Verification struct {
					Verified bool `json:"verified"`
				} `json:"verification"`
			} `json:"commit"`
			Parents []struct {
				SHA string `json:"sha"`
			} `json:"parents"`
		}
		if n > 10 {
			return false, nil
		}
		if err := w.gh.Get(ctx, "repos/"+repo+"/commits/"+at, &c); err != nil {
			return false, err
		}
		if len(c.Parents) != 2 || c.Committer.Login != "web-flow" || !c.Commit.Verification.Verified {
			w.weighed.Store(key, false)
			return false, nil
		}
		base := "main"
		if r := w.repoNamed(repo); r != nil {
			base = cmp.Or(r.Default, base)
		}
		var from struct {
			Status string `json:"status"` // of what was taken in, seen from the base
		}
		if err := w.gh.Get(ctx, "repos/"+repo+"/compare/"+url.PathEscape(base)+"..."+c.Parents[1].SHA+"?per_page=1", &from); err != nil {
			return false, err
		}
		if from.Status != "behind" && from.Status != "identical" {
			w.weighed.Store(key, false)
			return false, nil
		}
		at = c.Parents[0].SHA
	}
	w.weighed.Store(key, true)
	return true, nil
}

func (w *Watcher) repoNamed(name string) *Repo {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	if r := w.state.Repos[name]; r != nil {
		is := *r
		return &is
	}
	return nil
}

// needless is whether a change needs no review: it is small, or an update of Dependabot's or the dashboard's own App.
func (w *Watcher) needless(ctx context.Context, p *Pull) (bool, error) {
	if p.Added+p.Removed <= reviewSmall && p.Files > 0 {
		return true, nil
	}
	key := fmt.Sprintf("needless %s %s %s %d %d", p.Repo, p.Commit, p.Base, p.Added, p.Removed) // (against another base the same commit is another change)
	if v, known := w.weighed.Load(key); known {
		return v.(bool), nil
	}
	is := false
	if p.Bot {
		commits, err := Pages[struct {
			Author *person `json:"author"`
		}](ctx, w.gh, pullPath(p)+"/commits", "", 250)
		if err != nil {
			return false, err
		}
		own := ""
		if v, err := w.store.Settings(); err == nil && v.App != nil {
			own = v.App.Slug + "[bot]"
		}
		is = len(commits) > 0
		for _, c := range commits { // (a coding agent that works as an App is an agent; nobody's commit is anybody's)
			is = is && c.Author != nil && (c.Author.Login == dependabot || c.Author.Login == own)
		}
	}
	if !is {
		files, err := Pages[File](ctx, w.gh, pullPath(p)+"/files", "", 3000)
		if err != nil {
			return false, err
		}
		lines := 0
		for _, f := range files {
			if codeFile.MatchString(f.Name) && !madeFile.MatchString(f.Name) {
				lines += f.Added + f.Removed
			}
		}
		is = lines <= reviewSmall
	}
	w.weighed.Store(key, is)
	return is, nil
}

// passedAt is when CI was through.
func (p *Pull) passedAt() (at time.Time) {
	for _, c := range p.Checks {
		if (c.Name == gateCheck || strings.HasSuffix(c.Name, gateJob)) && c.State == "passed" && (at.IsZero() || c.Ended.Before(at)) {
			at = c.Ended
		}
	}
	return at
}

// asks is whether the owner has to say what becomes of it: a finding is open, or nobody came to review it.
func (p *Pull) asks(now time.Time) bool {
	return p.Merge == "finding" || p.Merge == "review" && !p.passedAt().IsZero() && now.Sub(p.passedAt()) >= reviewLate
}

func openFindings(n int) string {
	if n > 1 {
		return fmt.Sprintf("%d findings are open", n)
	}
	return "1 finding is open"
}

// overdue tells the owner once of each that has come to wait for them, which no webhook says.
func (w *Watcher) overdue(now time.Time) {
	those := []Pull{}
	w.state.mu.RLock()
	for _, p := range w.state.Pulls {
		if p.asks(now) {
			those = append(those, *p)
		}
	}
	w.state.mu.RUnlock()
	w.forget()
	for _, p := range those {
		key := "asks " + pullKey(p.Repo, p.Number) + " " + p.Commit + p.Merge
		if _, told := w.weighed.LoadOrStore(key, true); told {
			continue
		}
		w.hub.tell("pull:" + pullKey(p.Repo, p.Number))
		w.notify.unreviewed(&p)
	}
}

// forget lets go of what was remembered of commits long merged. What the owner was asked stays: they are asked once.
func (w *Watcher) forget() {
	n := 0
	w.weighed.Range(func(_, _ any) bool { n++; return n <= 5000 })
	if n > 5000 {
		w.weighed.Range(func(k, _ any) bool {
			if !strings.HasPrefix(k.(string), "asks ") {
				w.weighed.Delete(k)
			}
			return true
		})
	}
}

// sayReview says on GitHub how the review of a commit stands, where that is news. Two looks at the same time can come here
// in either order, so what is said is what the dashboard knows when it is this one's turn.
func (w *Watcher) sayReview(ctx context.Context, p *Pull) {
	for n := range 5 { // (a word that did not reach GitHub would hold a reviewed change until something else happens to it)
		if w.saidReview(ctx, p) {
			return
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(w.pause << n):
		}
	}
}

func (w *Watcher) saidReview(ctx context.Context, p *Pull) bool {
	if p.State != "open" || p.Review == "" || !w.gh.may(ctx, "checks") {
		return true
	}
	w.saying.Lock()
	defer w.saying.Unlock()
	w.state.mu.RLock()
	now := w.state.Pulls[pullKey(p.Repo, p.Number)]
	if now != nil {
		is := *now
		now = &is
	}
	w.state.mu.RUnlock()
	if now == nil || now.Commit != p.Commit || now.State != "open" || now.Review == "" {
		return true // (what came since has a look of its own)
	}
	p = now
	key := pullKey(p.Repo, p.Number) + " " + p.Commit
	if _, let := w.letIn.Load(key); let { // the owner merges it as it is, at this moment
		return true
	}
	word := p.Review + strconv.Itoa(p.Findings)
	had := ""
	for _, c := range p.Checks {
		if c.Name == reviewCheck {
			had = c.State
		}
	}
	if !w.wantsReview() && had != "running" { // (one that was asked for before it was turned off is let go of)
		return true
	}
	if said, is := w.weighed.Load("said " + key); is && said == word || !is && had == "passed" && (p.Review == "reviewed" || p.Review == "none") {
		return true
	}
	title, says, conclusion := "Reviewed by fresh agents", "What they found, and what became of it, is in the pull request's conversation.", "success"
	switch p.Review {
	case "none":
		title, says = "No review needed", "The change is small, or it is an update by Dependabot."
	case "due":
		title, conclusion = "Waiting for a review by fresh agents", ""
		says = "Whoever wrote this change has it reviewed: `standards review` in a checkout says how many fresh agents to start and what to give them, and `standards wait` puts what they found here. " +
			"After a push, `standards wait` says it for the new commit.\n\nWithout the command: `curl -fsSL https://get.prabhas.io/standards/install.sh | sh`. The owner alone can merge without a review, on the dashboard."
	case "open":
		title, conclusion = openFindings(p.Findings), ""
		says = "Mend it, set its `state` to `fixed` where the review was written, and run `standards wait` again. What is marked `must` cannot be left by an agent: the owner decides, on the dashboard."
	}
	if err := w.checkReview(ctx, p, title, says, conclusion); err != nil {
		slog.Warn("how a review stands could not be said", "pull", key, "error", err)
		return false
	}
	w.weighed.Store("said "+key, word)
	return true
}

func (w *Watcher) checkReview(ctx context.Context, p *Pull, title, says, conclusion string) error {
	in := map[string]any{"name": reviewCheck, "head_sha": p.Commit, "status": "in_progress", "details_url": fmt.Sprintf("%s/pulls/%s/%d", w.address, p.Repo, p.Number),
		"output": map[string]string{"title": title, "summary": says}}
	if conclusion != "" {
		in["status"], in["conclusion"] = "completed", conclusion
	}
	return w.gh.Send(ctx, http.MethodPost, "repos/"+p.Repo+"/check-runs", in, nil)
}

// reweigh looks at every open pull request again, after the switch was used.
func (w *Watcher) reweigh() {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	for key := range w.state.Pulls {
		w.poke(key)
	}
}

// ---- What the owner does ----------------------------------------------------------------------------------

// ReviewDo is what the switch is to be.
type ReviewDo struct {
	On *bool `json:"on"`
}

var errOnlyOwner = say{403, "Only the owner can do that, in a browser that is signed in or with the passcode.", 0}

// setReview is the switch. An agent may turn it on, and never off: it is what agents are held to.
func (s *Server) setReview(w http.ResponseWriter, r *http.Request) (Prefs, error) {
	body, err := io.ReadAll(r.Body)
	if err != nil {
		return Prefs{}, err
	}
	r.Body = io.NopCloser(bytes.NewReader(body))
	var in struct { // (read once: what is asked a passcode for is the very thing that is done)
		ReviewDo
		Proof json.RawMessage `json:"proof"`
	}
	if err := read(r, &in); err != nil {
		return Prefs{}, err
	}
	if in.On == nil {
		return Prefs{}, say{400, "Say whether it is on.", 0}
	}
	by, err := s.who(r)
	switch {
	case err != nil:
		return Prefs{}, err
	case !by.in():
		return Prefs{}, errSignedOut
	case *in.On || by.browser != nil:
	case by.token == nil || passed(r):
		return Prefs{}, errOnlyOwner
	default: // (off alone takes a passcode: with it, whoever holds the token is the owner)
		r.Body = io.NopCloser(bytes.NewReader(body))
		if err := s.proven(r); err != nil {
			return Prefs{}, err
		}
	}
	if *in.On && !s.gh.may(r.Context(), "checks") {
		return Prefs{}, say{409, "GitHub would hold nothing: the dashboard's App may not write checks yet. Settings says how, beside \"Green pull requests wait for one more machine\". Then turn this on again.", 0}
	}
	err = s.store.Change(func(v *Settings) error { v.Review = *in.On; return nil })
	s.done(r, map[bool]string{true: "turn on", false: "turn off"}[*in.On], "Review before merging", err)
	if err != nil {
		return Prefs{}, err
	}
	s.hub.tell("settings")
	s.keepGate(r.Context())
	s.watch.reweigh()
	return s.settings(w, r)
}

// mergeUnreviewed merges what passed and has no review, or one with a finding that is open.
func (s *Server) mergeUnreviewed(_ http.ResponseWriter, r *http.Request) (*Pull, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return nil, err
	}
	number, err := strconv.Atoi(r.PathValue("number"))
	if err != nil {
		return nil, errNotThere
	}
	var in PullDo
	if r.ContentLength != 0 {
		if err := read(r, &in); err != nil {
			return nil, err
		}
	}
	if by, err := s.who(r); err != nil {
		return nil, err
	} else if by.browser == nil && in.Commit == "" {
		return nil, say{400, "Say which commit: `commit` is the one that was shown.", 0}
	}
	ctx := r.Context()
	p, err := s.pullNow(ctx, repo.Name, number, true)
	if err != nil {
		return nil, err
	}
	switch {
	case in.Commit != "" && in.Commit != p.Commit:
		err = errMoved
	case p.Merge == "ready" || p.Merge == "checking":
		err = errors.New("It is ready now: press Merge")
	case p.Merge != "review" && p.Merge != "finding":
		err = fmt.Errorf("It cannot be merged now. %s.", words.NotYet[p.Merge])
	default:
		err = s.letsIn(ctx, p)
	}
	s.done(r, map[bool]string{true: "merge with an open finding", false: "merge without a review"}[p.Merge == "finding"], pullKey(repo.Name, number), err)
	if err != nil {
		s.watch.poke(pullKey(repo.Name, number))
		return nil, refused(err)
	}
	return s.watch.after("merge", p), nil
}

func (s *Server) letsIn(ctx context.Context, p *Pull) (err error) {
	key := pullKey(p.Repo, p.Number) + " " + p.Commit
	if _, at := s.watch.letIn.LoadOrStore(key, true); at {
		return errors.New("It is being merged already")
	}
	defer func() {
		if err != nil { // it was not merged: the next look says again that the review is due
			s.watch.weighed.Delete("said " + key)
			s.watch.letIn.Delete(key)
		}
	}()
	if s.gh.may(ctx, "checks") {
		s.watch.saying.Lock() // (whoever says something else of it at this moment is let finish)
		err := s.watch.checkReview(ctx, p, "Merged by the owner as it is", "The owner looked at how the review stands and merged it.", "success")
		s.watch.saying.Unlock()
		if err != nil {
			return err
		}
	}
	for n := range 3 { // GitHub takes a moment to count the check, and until it is merged anybody could
		if n > 0 {
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(s.watch.pause << (n - 1)):
			}
		}
		err = s.merge(ctx, p)
		if no := (*Refusal)(nil); err == nil || !errors.As(err, &no) || no.Status != 405 {
			break
		}
	}
	return err
}

// unreviewed is told once of each commit that waits for the owner.
func (n *Notifier) unreviewed(p *Pull) {
	x := Notice{Kind: "needs", What: "review", Mood: "caution", Title: fmt.Sprintf("%s #%d waits for a review", short(p.Repo), p.Number), Text: p.Title + ": CI passed an hour ago, and nobody has come to review it.",
		Link: fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), URL: p.URL, Repo: p.Repo, Pull: p.Number, Commit: p.Commit, Thing: "pull " + pullKey(p.Repo, p.Number)}
	if p.Merge == "finding" {
		x.Title, x.Text = fmt.Sprintf("%s #%d: %s", short(p.Repo), p.Number, openFindings(p.Findings)), p.Title+": it is yours to decide."
	}
	n.say("review "+pullKey(p.Repo, p.Number)+p.Commit+p.Merge, x)
}
